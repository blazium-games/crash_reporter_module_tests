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
            streams.setdefault(kind, at)
    out = {"threads": [], "crashed": None, "code": None}
    if THREADS in streams:
        at = streams[THREADS]
        out["threads"] = [struct.unpack_from("<I", data, at + 4 + 48 * i)[0] for i in range(struct.unpack_from("<I", data, at)[0])]
    if EXCEPTION in streams:
        at = streams[EXCEPTION]
        out["crashed"], out["code"] = struct.unpack_from("<I", data, at)[0], struct.unpack_from("<I", data, at + 8)[0]
    return out
