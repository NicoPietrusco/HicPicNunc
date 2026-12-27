"""Tests for hicpicnunc.core.containers."""

from __future__ import annotations

import io
import struct
import zlib

import piexif
import pytest
from PIL import Image

from hicpicnunc.core.containers import (
    UnsupportedContainerError,
    exif_tiff_block,
    heif_exif,
    heif_with_exif,
    png_with_exif,
    webp_with_exif,
)

DATED = exif_tiff_block(piexif.dump({"0th": {piexif.ImageIFD.DateTime: b"2021:07:08 09:10:11"}}))
GPS = exif_tiff_block(
    piexif.dump({"GPS": {piexif.GPSIFD.GPSLatitudeRef: b"N", piexif.GPSIFD.GPSAltitude: (1, 1)}})
)


def _encode(img: Image.Image, fmt: str, **save_kw) -> bytes:
    buffer = io.BytesIO()
    img.save(buffer, format=fmt, **save_kw)
    return buffer.getvalue()


def _decode(data: bytes) -> tuple[str, tuple[int, int], bytes, bytes | None]:
    with Image.open(io.BytesIO(data)) as img:
        return img.mode, img.size, img.tobytes(), img.info.get("exif")


def _noise() -> Image.Image:
    return Image.effect_noise((40, 30), 64).convert("RGB")


def _png_text_chunk(keyword: bytes, text: bytes) -> bytes:
    body = b"tEXt" + keyword + b"\x00" + text
    return struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body))


def test_png_exif_goes_before_the_image_data() -> None:
    data = _encode(_noise(), "PNG")

    out = png_with_exif(data, DATED)

    assert out.index(b"eXIf") < out.index(b"IDAT")
    mode, size, pixels, exif = _decode(out)
    assert (mode, size, pixels) == _decode(data)[:3]
    assert exif_tiff_block(exif or b"") == DATED


def test_png_legacy_exif_text_chunks_are_removed() -> None:
    data = _encode(_noise(), "PNG")
    ihdr_end = 8 + 25
    legacy = _png_text_chunk(b"Raw profile type exif", b"\nexif\n4\n00000000\n")
    comment = _png_text_chunk(b"Comment", b"kept")
    data = data[:ihdr_end] + legacy + comment + data[ihdr_end:]

    out = png_with_exif(data, None)

    assert b"Raw profile type exif" not in out
    assert comment in out


def test_png_truncated_file_is_refused() -> None:
    with pytest.raises(UnsupportedContainerError):
        png_with_exif(_encode(_noise(), "PNG")[:-20], DATED)


@pytest.mark.parametrize(
    ("mode", "save_kw"),
    [("RGB", {"quality": 50}), ("RGBA", {"lossless": True})],
    ids=["lossy", "lossless-alpha"],
)
def test_simple_webp_gets_an_extended_header_for_its_exif(mode: str, save_kw: dict) -> None:
    data = _encode(_noise().convert(mode), "WEBP", **save_kw)
    assert data[12:16] in (b"VP8 ", b"VP8L")  # the simple format, without VP8X

    out = webp_with_exif(data, DATED)

    assert out[12:16] == b"VP8X"
    mode_out, size, pixels, exif = _decode(out)
    assert (mode_out, size, pixels) == _decode(data)[:3]
    assert exif_tiff_block(exif or b"") == DATED


def test_webp_exif_is_replaced_and_removed_without_touching_the_image() -> None:
    data = _encode(_noise(), "WEBP", quality=50, exif=piexif.dump({"GPS": {1: b"N"}}))

    replaced = webp_with_exif(data, DATED)
    removed = webp_with_exif(data, None)

    assert exif_tiff_block(_decode(replaced)[3] or b"") == DATED
    assert _decode(removed)[3] is None
    assert removed[20] & 0x08 == 0  # VP8X no longer announces EXIF
    assert _decode(replaced)[:3] == _decode(removed)[:3] == _decode(data)[:3]


def _heic(exif: bytes | None = DATED) -> bytes:
    kw = {"exif": b"Exif\x00\x00" + exif} if exif else {}
    return _encode(_noise(), "HEIF", quality=50, **kw)


def test_heic_exif_that_fits_is_rewritten_in_place() -> None:
    data = _heic(DATED + bytes(64))

    out = heif_with_exif(data, DATED)

    assert len(out) == len(data)
    assert heif_exif(out) == DATED
    assert _decode(out)[:3] == _decode(data)[:3]


def test_larger_heic_exif_goes_into_a_new_box_and_the_old_one_is_wiped() -> None:
    data = _heic(GPS)
    bigger = DATED + bytes(200)

    out = heif_with_exif(data, bigger)

    assert heif_exif(out) == bigger
    assert out[len(data) + 4 : len(data) + 8] == b"mdat"
    assert GPS not in out
    assert _decode(out)[:3] == _decode(data)[:3]


def test_heic_without_an_exif_item_is_refused() -> None:
    data = _heic(None)

    assert heif_exif(data) is None
    with pytest.raises(UnsupportedContainerError):
        heif_with_exif(data, DATED)


def test_open_ended_last_box_is_closed_before_appending() -> None:
    data = bytearray(_heic(GPS))
    mdat = data.rindex(b"mdat") - 4
    data[mdat : mdat + 4] = bytes(4)  # size 0: the box runs to the end of the file

    out = heif_with_exif(bytes(data), DATED + bytes(200))

    assert struct.unpack(">I", out[mdat : mdat + 4])[0] == len(data) - mdat
    assert _decode(out)[:3] == _decode(bytes(data))[:3]
