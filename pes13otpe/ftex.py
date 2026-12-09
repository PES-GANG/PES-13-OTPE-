"""FTEX textures of the Fox Engine (PES 2018-2021, Football Life) -> image.

Header: "FTEX", version (float), pixel format (u16) @8, width @10, height @12, depth @14, mip count @16.
Mip table @64, 16 bytes per mip: offset u32, real size u32, packed size u32, index u8, ftexs u8,
chunk count u16. The mip data starts with one 8-byte entry per chunk (packed size u16, real size u16,
offset u32, relative to the mip; high bit = stored) followed by the chunks (zlib, or stored).
Only the biggest mip (the full texture) is read.
"""

import io
import struct
import zlib

from PIL import Image


def mip0(b):
    if b[:4] != b"FTEX":
        raise ValueError("not an FTEX texture")
    fmt, w, h = struct.unpack_from("<HHH", b, 8)
    off, size, packed, idx, ftexs, chunks = struct.unpack_from("<IIIBBH", b, 64)
    if ftexs != 0:
        raise ValueError("texture data is in a separate .ftexs file")
    out = bytearray()
    for c in range(max(chunks, 1)):
        if chunks == 0:
            out += b[off:off + packed]
            break
        cs, ds, co = struct.unpack_from("<HHI", b, off + 8 * c)
        start = off + (co & 0x7FFFFFFF)
        raw = b[start:start + cs]
        if co & 0x80000000:
            out += raw
        else:
            try:
                out += zlib.decompress(raw)
            except zlib.error:
                out += raw
    return fmt, w, h, bytes(out[:size])


def _dds(w, h, fourcc, data):
    pf = struct.pack("<II4sIIIII", 32, 4, fourcc, 0, 0, 0, 0, 0)
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, 0x1007 | 0x80000, h, w, len(data), 0, 1)
    return head + b"\0" * 44 + pf + struct.pack("<IIIII", 0x1000, 0, 0, 0, 0) + data


BC7 = 11        # pixel format of the textures made by FL Mod Studio / newer packs (1 byte per pixel, like DXT5)


def _dds_dx10(w, h, dxgi, data):
    pf = struct.pack("<II4sIIIII", 32, 4, b"DX10", 0, 0, 0, 0, 0)
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, 0x1007 | 0x80000, h, w, len(data), 0, 1)
    return head + b"\0" * 44 + pf + struct.pack("<IIIII", 0x1000, 0, 0, 0, 0) + struct.pack("<IIIII", dxgi, 3, 0, 1, 0) + data


def to_image(b):
    """The texture as an RGBA PIL image."""
    fmt, w, h, data = mip0(b)
    n = w * h
    if fmt == BC7 and len(data) == n:
        try:
            return Image.open(io.BytesIO(_dds_dx10(w, h, 98, data))).convert("RGBA")
        except Exception as e:
            raise ValueError("BC7 texture: this Pillow cannot decode it (%s); update Pillow" % e)
    if len(data) >= n * 4:
        return Image.frombytes("RGBA", (w, h), data[:n * 4], "raw", "BGRA")
    fourcc = b"DXT1" if len(data) * 2 <= n else b"DXT5"
    return Image.open(io.BytesIO(_dds(w, h, fourcc, data))).convert("RGBA")
