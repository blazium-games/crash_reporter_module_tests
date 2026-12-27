"""The few facts the check needs from a minidump."""

import struct

THREADS, EXCEPTION, SYSTEM = 3, 6, 7


def read(data):
    if data[:4] != b"MDMP":
        raise ValueError("not a minidump")
    count, table = struct.unpack_from("<II", data, 8)
    streams = {}
    for i in range(count):
        kind, size, at = struct.unpack_from("<III", data, table + 12 * i)
        if size:
            streams.setdefault(kind, (at, size))
    out = {"threads": [], "crashed": None, "code": None}
    if THREADS in streams:
        at, size = streams[THREADS]
        count = struct.unpack_from("<I", data, at)[0]
        first = at + size - 48 * count # On macOS four empty bytes stand before the first thread.
        out["threads"] = [struct.unpack_from("<I", data, first + 48 * i)[0] for i in range(count)]
    if EXCEPTION in streams:
        at = streams[EXCEPTION][0]
        out["crashed"], out["code"] = struct.unpack_from("<I", data, at)[0], struct.unpack_from("<I", data, at + 8)[0]
    return out
