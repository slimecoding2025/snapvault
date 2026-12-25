# snapvault

Backups that store every piece of data **once**, and that you can **verify** before you need them. Pure Python, no dependencies.

## Why

Copying a folder every day wastes space, and a backup you never checked may be broken. snapvault cuts files into content defined chunks, stores each unique chunk compressed under its SHA-256 name, and can re-read all of them on demand.

## Install

```bash
pip install git+https://github.com/slimecoding2025/snapvault
```

## Use

```bash
snapvault -r /mnt/disk/vault init
snapvault -r /mnt/disk/vault backup ~/Documents --exclude node_modules
snapvault -r /mnt/disk/vault list
snapvault -r /mnt/disk/vault restore latest ./restored
snapvault -r /mnt/disk/vault verify
snapvault -r /mnt/disk/vault forget --keep 7
```

## How it works

```
files -> gear hash chunker -> SHA-256 -> zlib -> objects/ab/cdef...
                                   \-> snapshots/<time>.json
```

* Chunk boundaries follow the content, so a small edit does not re-upload the whole file.
* Unchanged files (same size and modification time) are not read again.
* Writes are atomic: an interrupted backup does not damage earlier ones.
* Restore never overwrites an existing file and rejects paths that escape the target.

## Limits

* **Not encrypted.** Keep the repository on a disk you trust.
* Symbolic links and empty folders are not saved.
* One process per repository: do not run `backup` and `forget` at the same time.
* Written in Python, so the first backup of very large data sets is slow (a few MB per second).

## Test

```bash
python -m unittest discover -s tests
```
