"""
Write EXIF into PNG, WebP and HEIC/HEIF files without decoding their image data.

Each writer edits only the file's container (PNG chunks, RIFF chunks, ISOBMFF boxes) and
copies every other byte unchanged, so pixels, animation frames, HDR gain maps and
thumbnails come through intact. EXIF is passed as a bare TIFF block (no "Exif" header);
None removes it. A file a writer can't edit safely raises UnsupportedContainerError.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass


class UnsupportedContainerError(ValueError):
    """The file's layout can't be edited without risking its image data."""


def exif_tiff_block(exif_bytes: bytes) -> bytes:
    """piexif.dump() output without its "Exif\\0\\0" header."""
    return exif_bytes[6:] if exif_bytes.startswith(b"Exif\x00\x00") else exif_bytes


# --- PNG -------------------------------------------------------------------------------

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Text chunks that ImageMagick and exiftool use for EXIF in PNGs older than eXIf.
_PNG_EXIF_TEXT_KEYWORDS = frozenset({b"Raw profile type exif", b"Raw profile type APP1"})


def _png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """(type, whole chunk bytes) for each chunk, length and CRC included."""
    if not data.startswith(_PNG_SIGNATURE):
        raise UnsupportedContainerError("not a PNG")
    chunks = []
    pos = len(_PNG_SIGNATURE)
    while pos < len(data):
        if pos + 12 > len(data):
            raise UnsupportedContainerError("truncated PNG chunk")
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        end = pos + 12 + length
        if end > len(data):
            raise UnsupportedContainerError("truncated PNG chunk")
        chunk_type = data[pos + 4 : pos + 8]
        chunks.append((chunk_type, data[pos:end]))
        pos = end
        if chunk_type == b"IEND":
            break
    return chunks


def _png_carries_exif(chunk_type: bytes, chunk: bytes) -> bool:
    if chunk_type == b"eXIf":
        return True
    if chunk_type in {b"tEXt", b"zTXt", b"iTXt"}:
        keyword = chunk[8:].split(b"\x00", 1)[0]
        return keyword in _PNG_EXIF_TEXT_KEYWORDS
    return False


def png_with_exif(data: bytes, tiff: bytes | None) -> bytes:
    """The PNG (still or animated) with its EXIF replaced by tiff, or removed."""
    chunks = [(t, c) for t, c in _png_chunks(data) if not _png_carries_exif(t, c)]
    if tiff:
        body = b"eXIf" + tiff
        exif_chunk = struct.pack(">I", len(tiff)) + body + struct.pack(">I", zlib.crc32(body))
        # eXIf must come before the image data.
        first_idat = next((i for i, (t, _) in enumerate(chunks) if t == b"IDAT"), None)
        if first_idat is None:
            raise UnsupportedContainerError("PNG has no image data")
        chunks.insert(first_idat, (b"eXIf", exif_chunk))
    return _PNG_SIGNATURE + b"".join(c for _, c in chunks)


# --- WebP ------------------------------------------------------------------------------

_VP8X_EXIF_FLAG = 0x08
_VP8X_ALPHA_FLAG = 0x10


def _webp_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """(fourcc, whole chunk bytes) for each chunk, header and padding included."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise UnsupportedContainerError("not a WebP")
    (riff_size,) = struct.unpack("<I", data[4:8])
    end_of_riff = min(8 + riff_size, len(data))
    chunks = []
    pos = 12
    while pos + 8 <= end_of_riff:
        fourcc = data[pos : pos + 4]
        (length,) = struct.unpack("<I", data[pos + 4 : pos + 8])
        end = pos + 8 + length + (length & 1)
        if pos + 8 + length > end_of_riff:
            raise UnsupportedContainerError("truncated WebP chunk")
        chunks.append((fourcc, data[pos:end]))
        pos = end
    if not chunks:
        raise UnsupportedContainerError("empty WebP")
    return chunks


def _webp_chunk(fourcc: bytes, payload: bytes) -> bytes:
    return fourcc + struct.pack("<I", len(payload)) + payload + b"\x00" * (len(payload) & 1)


def _vp8x_for_simple_webp(fourcc: bytes, chunk: bytes) -> bytes:
    """A VP8X chunk for a simple-format (VP8 or VP8L only) WebP, which has none."""
    payload = chunk[8:]
    flags = 0
    if fourcc == b"VP8 " and payload[3:6] == b"\x9d\x01\x2a":
        width, height = (v & 0x3FFF for v in struct.unpack("<HH", payload[6:10]))
    elif fourcc == b"VP8L" and payload[:1] == b"\x2f":
        (bits,) = struct.unpack("<I", payload[1:5])
        width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if bits >> 28 & 1:
            flags |= _VP8X_ALPHA_FLAG
    else:
        raise UnsupportedContainerError("unknown WebP bitstream")
    size = struct.pack("<I", width - 1)[:3] + struct.pack("<I", height - 1)[:3]
    return _webp_chunk(b"VP8X", bytes([flags, 0, 0, 0]) + size)


def webp_with_exif(data: bytes, tiff: bytes | None) -> bytes:
    """The WebP (still or animated) with its EXIF replaced by tiff, or removed."""
    chunks = [(f, c) for f, c in _webp_chunks(data) if f != b"EXIF"]
    if chunks[0][0] != b"VP8X":
        if not tiff:
            body = b"".join(c for _, c in chunks)
            return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body
        if len(chunks) != 1:
            raise UnsupportedContainerError("simple WebP with extra chunks")
        chunks.insert(0, (b"VP8X", _vp8x_for_simple_webp(*chunks[0])))

    vp8x = bytearray(chunks[0][1])
    if tiff:
        vp8x[8] |= _VP8X_EXIF_FLAG
        # EXIF goes after the image data and before XMP.
        xmp = next((i for i, (f, _) in enumerate(chunks) if f == b"XMP "), len(chunks))
        chunks.insert(xmp, (b"EXIF", _webp_chunk(b"EXIF", tiff)))
    else:
        vp8x[8] &= ~_VP8X_EXIF_FLAG & 0xFF
    chunks[0] = (b"VP8X", bytes(vp8x))
    body = b"".join(c for _, c in chunks)
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body


# --- HEIC / HEIF (ISOBMFF) ---------------------------------------------------------------


@dataclass
class _Box:
    type: bytes
    start: int  # offset of the box header
    payload: int  # offset of the box contents
    end: int


def _boxes(data: bytes, start: int, end: int) -> list[_Box]:
    boxes = []
    pos = start
    while pos + 8 <= end:
        size, box_type = struct.unpack(">I4s", data[pos : pos + 8])
        header = 8
        if size == 1:
            if pos + 16 > end:
                raise UnsupportedContainerError("truncated box")
            (size,) = struct.unpack(">Q", data[pos + 8 : pos + 16])
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            raise UnsupportedContainerError(f"bad {box_type!r} box size")
        boxes.append(_Box(box_type, pos, pos + header, pos + size))
        pos += size
    return boxes


def _child(boxes: list[_Box], box_type: bytes) -> _Box | None:
    found = [b for b in boxes if b.type == box_type]
    if len(found) > 1:
        raise UnsupportedContainerError(f"several {box_type!r} boxes")
    return found[0] if found else None


@dataclass
class _Extent:
    offset_pos: int  # file position of the extent_offset field
    length_pos: int
    start: int  # file position of the extent's first byte
    length: int


@dataclass
class _ItemLocation:
    item_id: int
    construction_method: int
    base_offset: int
    extents: list[_Extent]


class _Reader:
    def __init__(self, data: bytes, pos: int) -> None:
        self.data = data
        self.pos = pos

    def uint(self, size: int) -> int:
        if size == 0:
            return 0
        value = int.from_bytes(self.data[self.pos : self.pos + size], "big")
        self.pos += size
        return value


@dataclass
class _Heif:
    data: bytes
    iloc: _Box
    offset_size: int
    length_size: int
    locations: list[_ItemLocation]
    exif_ids: list[int]


def _exif_item_ids(data: bytes, iinf: _Box) -> list[int]:
    reader = _Reader(data, iinf.payload)
    version = reader.uint(4) >> 24
    count = reader.uint(2 if version == 0 else 4)
    ids = []
    for entry in _boxes(data, reader.pos, iinf.end)[:count]:
        if entry.type != b"infe":
            continue
        entry_version = data[entry.payload]
        if entry_version < 2:
            continue  # versions 0 and 1 have no item type, so can't be Exif
        id_size = 2 if entry_version == 2 else 4
        item_type_pos = entry.payload + 4 + id_size + 2
        if data[item_type_pos : item_type_pos + 4] == b"Exif":
            ids.append(int.from_bytes(data[entry.payload + 4 : entry.payload + 4 + id_size]))
    return ids


def _parse_iloc(data: bytes, iloc: _Box, idat: _Box | None) -> tuple[int, int, list[_ItemLocation]]:
    reader = _Reader(data, iloc.payload)
    version = reader.uint(4) >> 24
    if version > 2:
        raise UnsupportedContainerError(f"iloc version {version}")
    sizes = reader.uint(2)
    offset_size, length_size = sizes >> 12, (sizes >> 8) & 0xF
    base_offset_size, index_size = (sizes >> 4) & 0xF, sizes & 0xF
    if version == 0:
        index_size = 0
    count = reader.uint(2 if version < 2 else 4)
    locations = []
    for _ in range(count):
        item_id = reader.uint(2 if version < 2 else 4)
        method = reader.uint(2) & 0xF if version > 0 else 0
        if method > 1:
            raise UnsupportedContainerError(f"construction method {method}")
        if reader.uint(2) != 0:
            raise UnsupportedContainerError("item data in another file")
        base_offset = reader.uint(base_offset_size)
        extents = []
        for _ in range(reader.uint(2)):
            reader.uint(index_size)
            offset_pos = reader.pos
            offset = reader.uint(offset_size)
            length_pos = reader.pos
            length = reader.uint(length_size)
            start = base_offset + offset
            if method == 1:
                if idat is None:
                    raise UnsupportedContainerError("item in a missing idat box")
                start += idat.payload
            extents.append(_Extent(offset_pos, length_pos, start, length))
        locations.append(_ItemLocation(item_id, method, base_offset, extents))
    if reader.pos > iloc.end:
        raise UnsupportedContainerError("truncated iloc box")
    return offset_size, length_size, locations


def _parse_heif(data: bytes) -> _Heif:
    top = _boxes(data, 0, len(data))
    if not top or top[0].type != b"ftyp":
        raise UnsupportedContainerError("not an ISOBMFF file")
    meta = _child(top, b"meta")
    if meta is None:
        raise UnsupportedContainerError("no meta box")
    children = _boxes(data, meta.payload + 4, meta.end)  # meta is a FullBox
    iinf, iloc = _child(children, b"iinf"), _child(children, b"iloc")
    if iinf is None or iloc is None:
        raise UnsupportedContainerError("no iinf or iloc box")
    offset_size, length_size, locations = _parse_iloc(data, iloc, _child(children, b"idat"))
    exif_ids = _exif_item_ids(data, iinf)
    for location in locations:
        for extent in location.extents:
            if extent.length == 0 or extent.start + extent.length > len(data):
                raise UnsupportedContainerError(f"item {location.item_id} has no fixed extent")
    return _Heif(data, iloc, offset_size, length_size, locations, exif_ids)


def _exif_location(heif: _Heif) -> _ItemLocation | None:
    if not heif.exif_ids:
        return None
    if len(heif.exif_ids) > 1:
        raise UnsupportedContainerError("several Exif items")
    for location in heif.locations:
        if location.item_id == heif.exif_ids[0]:
            return location
    raise UnsupportedContainerError("Exif item has no location")


def heif_exif(data: bytes) -> bytes | None:
    """The bare TIFF block of a HEIC/HEIF's Exif item, as stored, or None without one."""
    heif = _parse_heif(data)
    location = _exif_location(heif)
    if location is None:
        return None
    payload = b"".join(data[e.start : e.start + e.length] for e in location.extents)
    if len(payload) < 4:
        return None
    (tiff_offset,) = struct.unpack(">I", payload[:4])
    return payload[4 + tiff_offset :] or None


# An Exif item with no tags, written where tags must go and an item can't be dropped.
_EMPTY_TIFF = b"MM\x00\x2a\x00\x00\x00\x08\x00\x00\x00\x00\x00\x00"


def heif_with_exif(data: bytes, tiff: bytes | None) -> bytes:
    """
    The HEIC/HEIF with its Exif item's contents replaced by tiff (or by an empty EXIF).

    The new EXIF overwrites the old one in place, or goes into a new mdat box at the end of
    the file when it doesn't fit, with the old bytes zeroed. Only the Exif item's extent in
    the iloc box changes, so no other offset moves. A file without an Exif item is refused:
    adding one would mean growing the meta box.
    """
    heif = _parse_heif(data)
    location = _exif_location(heif)
    if location is None:
        raise UnsupportedContainerError("no Exif item to replace")
    if len(location.extents) != 1:
        raise UnsupportedContainerError("Exif item split into several extents")
    extent = location.extents[0]
    others = [e for loc in heif.locations if loc is not location for e in loc.extents]
    if any(
        e.start < extent.start + extent.length and extent.start < e.start + e.length for e in others
    ):
        raise UnsupportedContainerError("Exif item shares bytes with another item")

    payload = struct.pack(">I", 6) + b"Exif\x00\x00" + (tiff or _EMPTY_TIFF)
    if heif.length_size == 0 or len(payload) >= 1 << (8 * heif.length_size):
        raise UnsupportedContainerError("Exif length doesn't fit the iloc box")
    out = bytearray(data)
    out[extent.start : extent.start + extent.length] = bytes(extent.length)
    if len(payload) <= extent.length:
        new_start = extent.start
    else:
        if location.construction_method != 0:
            raise UnsupportedContainerError("larger Exif in an idat box")
        _close_open_ended_last_box(out)
        new_start = len(out) + 8
        new_offset = new_start - location.base_offset
        if heif.offset_size == 0 or new_offset >= 1 << (8 * heif.offset_size):
            raise UnsupportedContainerError("Exif offset doesn't fit the iloc box")
        out += struct.pack(">I4s", 8 + len(payload), b"mdat")
        out += bytes(len(payload))
        out[extent.offset_pos : extent.offset_pos + heif.offset_size] = new_offset.to_bytes(
            heif.offset_size
        )
    out[new_start : new_start + len(payload)] = payload
    out[extent.length_pos : extent.length_pos + heif.length_size] = len(payload).to_bytes(
        heif.length_size
    )
    return bytes(out)


def _close_open_ended_last_box(data: bytearray) -> None:
    """Give a last box that runs to the end of the file (size 0) its real size."""
    boxes = _boxes(bytes(data), 0, len(data))
    last = boxes[-1]
    (size,) = struct.unpack(">I", data[last.start : last.start + 4])
    if size != 0:
        return
    if last.end - last.start >= 1 << 32:
        raise UnsupportedContainerError("open-ended box too large to close")
    data[last.start : last.start + 4] = struct.pack(">I", last.end - last.start)
