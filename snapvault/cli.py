"""Command line interface."""

import argparse
import sys

from . import __version__
from .repository import Repository, VaultError


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def build_parser():
    parser = argparse.ArgumentParser(prog="snapvault", description="Deduplicating, verifiable backups.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-r", "--repo", required=True, help="repository folder")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    backup = sub.add_parser("backup")
    backup.add_argument("source")
    backup.add_argument("--exclude", action="append", default=[])
    sub.add_parser("list")
    restore = sub.add_parser("restore")
    restore.add_argument("snapshot", help="id, unique prefix or 'latest'")
    restore.add_argument("target")
    restore.add_argument("--only", help="glob, for example 'docs/*'")
    sub.add_parser("verify")
    forget = sub.add_parser("forget")
    forget.add_argument("--keep", type=int, required=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            Repository.init(args.repo)
            print(f"Created repository in {args.repo}")
            return 0
        repo = Repository(args.repo)
        repo.check()
        if args.command == "backup":
            name, stats = repo.backup(args.source, args.exclude)
            print(f"Snapshot {name}: {stats['files']} files, {human(stats['bytes'])}, "
                  f"{human(stats['new_bytes'])} new, {stats['reused']} unchanged")
            for line in stats["skipped"]:
                print(f"skipped {line}", file=sys.stderr)
            return 1 if stats["skipped"] else 0
        if args.command == "list":
            for name in repo.ids():
                snapshot = repo.load(name)
                print(f"{name}  {len(snapshot['files']):6} files  {snapshot['source']}")
        elif args.command == "restore":
            print(f"Restored {repo.restore(args.snapshot, args.target, args.only)} files")
        elif args.command == "verify":
            count, problems = repo.verify()
            for problem in problems:
                print(problem, file=sys.stderr)
            print(f"Checked {count} chunks, {len(problems)} damaged")
            return 1 if problems else 0
        elif args.command == "forget":
            removed, freed = repo.forget(args.keep)
            print(f"Removed {removed} snapshots, freed {human(freed)}")
        return 0
    except (VaultError, OSError) as error:
        print(f"snapvault: {error}", file=sys.stderr)
        return 2
