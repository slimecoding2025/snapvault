import io
import random
import tempfile
import unittest
from pathlib import Path

from snapvault.chunker import MAX_SIZE, chunks
from snapvault.repository import Repository, VaultError


def noise(size, seed=1):
    return random.Random(seed).randbytes(size)


class ChunkerTests(unittest.TestCase):
    def test_chunks_rebuild_the_input(self):
        data = noise(1_000_000)
        parts = list(chunks(io.BytesIO(data)))
        self.assertEqual(b"".join(parts), data)
        self.assertTrue(all(len(p) <= MAX_SIZE for p in parts))

    def test_insertion_only_changes_nearby_chunks(self):
        data = noise(2_000_000)
        before = set(chunks(io.BytesIO(data)))
        after = set(chunks(io.BytesIO(b"hello" + data)))
        self.assertLess(len(after - before), 4)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.source = self.base / "data"
        (self.source / "sub").mkdir(parents=True)
        (self.source / "a.bin").write_bytes(noise(300_000))
        (self.source / "sub" / "copy.bin").write_bytes(noise(300_000))
        (self.source / "empty").write_bytes(b"")
        self.repo = Repository.init(self.base / "vault")

    def test_round_trip_and_deduplication(self):
        _, stats = self.repo.backup(self.source)
        self.assertEqual(stats["new_bytes"], 300_000)
        self.assertEqual(self.repo.restore("latest", self.base / "out"), 3)
        for name in ("a.bin", "sub/copy.bin", "empty"):
            self.assertEqual((self.base / "out" / name).read_bytes(), (self.source / name).read_bytes())

    def test_unchanged_files_are_not_read_again(self):
        self.repo.backup(self.source)
        _, stats = self.repo.backup(self.source)
        self.assertEqual((stats["reused"], stats["new_bytes"]), (3, 0))

    def test_restore_never_overwrites(self):
        self.repo.backup(self.source)
        with self.assertRaises(VaultError):
            self.repo.restore("latest", self.source)

    def test_verify_detects_damage(self):
        self.repo.backup(self.source)
        self.assertEqual(self.repo.verify()[1], [])
        next(self.repo.objects.glob("??/*")).write_bytes(b"broken")
        self.assertTrue(self.repo.verify()[1])

    def test_forget_keeps_shared_chunks(self):
        self.repo.backup(self.source)
        (self.source / "a.bin").write_bytes(noise(100_000, seed=2))
        self.repo.backup(self.source)
        (self.source / "sub" / "copy.bin").unlink()
        self.repo.backup(self.source)
        removed, freed = self.repo.forget(1)
        self.assertEqual(removed, 2)
        self.assertGreater(freed, 0)
        self.assertEqual(self.repo.verify()[1], [])


if __name__ == "__main__":
    unittest.main()
