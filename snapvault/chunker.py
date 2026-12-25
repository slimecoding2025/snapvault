"""Content defined chunking with a gear rolling hash.

Boundaries depend on the content, not on the offset, so inserting a few bytes at
the start of a file only changes the chunks around the edit.
"""

import hashlib

MIN_SIZE = 16 * 1024
MAX_SIZE = 256 * 1024
MASK = 0xFFFF << 48  # 16 bits: a boundary roughly every 64 KiB after MIN_SIZE

GEAR = tuple(int.from_bytes(hashlib.sha256(bytes([i])).digest()[:8], "big") for i in range(256))


def cut(data):
    """Return the length of the first chunk of data."""
    end = min(len(data), MAX_SIZE)
    if end <= MIN_SIZE:
        return end
    value = 0
    for index in range(MIN_SIZE, end):
        value = ((value << 1) + GEAR[data[index]]) & 0xFFFFFFFFFFFFFFFF
        if not value & MASK:
            return index + 1
    return end


def chunks(stream):
    buffer = b""
    while True:
        if len(buffer) < MAX_SIZE:
            buffer += stream.read(MAX_SIZE * 4)
        if not buffer:
            return
        size = cut(buffer)
        yield buffer[:size]
        buffer = buffer[size:]
