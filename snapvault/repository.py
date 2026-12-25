"""On disk format: compressed chunks named by SHA-256, plus JSON snapshots."""

import hashlib
import json
import os
import tempfile
import zlib
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

from .chunker import chunks


class VaultError(Exception):
    pass


def _write_atomic(path, data):
    """A crash leaves either the old file or the new one, never half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class Repository:
    def __init__(self, root):
        self.root = Path(root)
        self.objects = self.root / "objects"
        self.snapshots = self.root / "snapshots"

    @classmethod
    def init(cls, root):
        repo = cls(root)
        if repo.root.exists() and any(repo.root.iterdir()):
            raise VaultError(f"{root} is not empty")
        repo.objects.mkdir(parents=True)
        repo.snapshots.mkdir()
        (repo.root / "version").write_text("1\n")
        return repo

    def check(self):
        if not (self.root / "version").is_file():
            raise VaultError(f"{self.root} is not a snapvault repository")

    # chunks ---------------------------------------------------------------
    def _object(self, digest):
        return self.objects / digest[:2] / digest[2:]

    def put(self, data):
        digest = hashlib.sha256(data).hexdigest()
        path = self._object(digest)
        if path.exists():
            return digest, False
        _write_atomic(path, zlib.compress(data, 6))
        return digest, True

    def get(self, digest):
        try:
            data = zlib.decompress(self._object(digest).read_bytes())
        except FileNotFoundError:
            raise VaultError(f"missing chunk {digest[:12]}") from None
        except zlib.error:
            raise VaultError(f"corrupt chunk {digest[:12]}") from None
        if hashlib.sha256(data).hexdigest() != digest:
            raise VaultError(f"corrupt chunk {digest[:12]}")
        return data

    # snapshots ------------------------------------------------------------
    def ids(self):
        self.check()
        return sorted(p.stem for p in self.snapshots.glob("*.json"))

    def load(self, name):
        ids = self.ids()
        if name == "latest" and ids:
            name = ids[-1]
        matches = [i for i in ids if i.startswith(name)]
        if len(matches) != 1:
            raise VaultError(f"no single snapshot matches '{name}'")
        return json.loads((self.snapshots / f"{matches[0]}.json").read_text(encoding="utf-8"))

    def backup(self, source, exclude=()):
        self.check()
        source = Path(source).resolve()
        if not source.is_dir():
            raise VaultError(f"{source} is not a directory")
        previous = {}
        for name in reversed(self.ids()):
            old = self.load(name)
            if old["source"] == str(source):
                previous = old["files"]
                break

        files, stats = {}, {"files": 0, "bytes": 0, "new_bytes": 0, "reused": 0, "skipped": []}
        vault = self.root.resolve()
        for current, dirs, names in os.walk(source):
            dirs[:] = sorted(
                d for d in dirs
                if Path(current, d).resolve() != vault
                and not any(fnmatch(d, p) for p in exclude)
            )
            for name in sorted(names):
                path = Path(current, name)
                relative = path.relative_to(source).as_posix()
                if path.is_symlink() or not path.is_file() or any(fnmatch(relative, p) for p in exclude):
                    continue
                try:
                    info = path.stat()
                    old = previous.get(relative)
                    if old and old["size"] == info.st_size and old["mtime_ns"] == info.st_mtime_ns \
                            and all(self._object(d).exists() for d in old["chunks"]):
                        entry = old
                        stats["reused"] += 1
                    else:
                        digests, size = [], 0
                        with path.open("rb") as stream:
                            for piece in chunks(stream):
                                digest, created = self.put(piece)
                                digests.append(digest)
                                size += len(piece)
                                stats["new_bytes"] += len(piece) if created else 0
                        entry = {"size": size, "mtime_ns": info.st_mtime_ns,
                                 "mode": info.st_mode & 0o777, "chunks": digests}
                except OSError as error:
                    stats["skipped"].append(f"{relative}: {error.strerror}")
                    continue
                files[relative] = entry
                stats["files"] += 1
                stats["bytes"] += entry["size"]

        now = datetime.now(timezone.utc)
        name = now.strftime("%Y%m%dT%H%M%S%f")
        snapshot = {"id": name, "created": now.isoformat(), "source": str(source), "files": files}
        _write_atomic(self.snapshots / f"{name}.json", json.dumps(snapshot).encode())
        return name, stats

    def restore(self, name, target, only=None):
        snapshot = self.load(name)
        target = Path(target).resolve()
        restored = 0
        for relative, entry in snapshot["files"].items():
            if only and not fnmatch(relative, only):
                continue
            path = (target / relative).resolve()
            if target not in path.parents:
                raise VaultError(f"unsafe path in snapshot: {relative}")
            if path.exists():
                raise VaultError(f"refusing to overwrite {path}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                for digest in entry["chunks"]:
                    out.write(self.get(digest))
            os.chmod(path, entry["mode"])
            os.utime(path, ns=(entry["mtime_ns"], entry["mtime_ns"]))
            restored += 1
        return restored

    def verify(self):
        """Read every chunk that any snapshot needs and report the damaged ones."""
        needed = {}
        for name in self.ids():
            for relative, entry in self.load(name)["files"].items():
                for digest in entry["chunks"]:
                    needed.setdefault(digest, f"{name}:{relative}")
        problems = []
        for digest, where in needed.items():
            try:
                self.get(digest)
            except VaultError as error:
                problems.append(f"{error} (used by {where})")
        return len(needed), problems

    def forget(self, keep):
        """Keep the newest snapshots and delete chunks nothing refers to."""
        if keep < 1:
            raise VaultError("--keep must be at least 1")
        removed = self.ids()[:-keep]
        for name in removed:
            (self.snapshots / f"{name}.json").unlink()
        live = {d for n in self.ids() for e in self.load(n)["files"].values() for d in e["chunks"]}
        freed = 0
        for path in self.objects.glob("??/*"):
            if path.parent.name + path.name not in live:
                freed += path.stat().st_size
                path.unlink()
        return len(removed), freed
