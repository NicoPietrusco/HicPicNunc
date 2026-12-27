"""Tests for hicpicnunc.core.exif."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import piexif
import pytest
from PIL import Image, ImageCms

from hicpicnunc.core.containers import (
    exif_tiff_block,
    heif_exif,
    heif_with_exif,
    png_with_exif,
    webp_with_exif,
)
from hicpicnunc.core.exif import (
    convert_to_degrees,
    exif_capture_timestamp,
    load_exif_nested,
    process_image_extract_and_embed,
)
from hicpicnunc.core.metadata_fields import ExifFieldConfig, build_exif_field_config


def _export(src: Path, config: ExifFieldConfig) -> dict:
    return process_image_extract_and_embed(src, src.parent / "out", config, write_json=False)


def test_image_without_exif_is_still_exported(make_jpeg) -> None:
    result = _export(make_jpeg("plain.jpg"), build_exif_field_config({}))

    assert "error" not in result
    assert Path(result["output_image"]).is_file()


def test_png_without_exif_is_still_exported(tmp_path: Path) -> None:
    src = tmp_path / "screenshot.png"
    Image.new("RGB", (8, 8)).save(src)

    assert Path(_export(src, build_exif_field_config({}))["output_image"]).is_file()


def test_excluded_gps_is_not_carried_over_when_nothing_else_survives(make_jpeg) -> None:
    src = make_jpeg(
        "gps_only.jpg",
        {
            "GPS": {
                piexif.GPSIFD.GPSLatitudeRef: b"N",
                piexif.GPSIFD.GPSLatitude: ((45, 1), (0, 1), (0, 1)),
            }
        },
    )
    result = _export(src, build_exif_field_config({"gps_location": False}))

    assert not piexif.load(result["output_image"])["GPS"]


def test_only_allowlisted_tags_are_embedded(make_jpeg) -> None:
    src = make_jpeg(
        "portrait.jpg",
        {"0th": {piexif.ImageIFD.Orientation: 6, piexif.ImageIFD.Make: b"Cam"}},
    )
    exif = piexif.load(_export(src, ExifFieldConfig(tags=["0th:Orientation"]))["output_image"])

    assert exif["0th"] == {piexif.ImageIFD.Orientation: 6}


def test_file_date_matches_capture_date(make_jpeg) -> None:
    src = make_jpeg(
        "dated.jpg", {"Exif": {piexif.ExifIFD.DateTimeOriginal: b"2019:01:02 03:04:05"}}
    )
    result = _export(src, build_exif_field_config({}))

    assert result["filesystem_date_set"]
    assert os.path.getmtime(result["output_image"]) == datetime(2019, 1, 2, 3, 4, 5).timestamp()


def test_json_sidecar_has_readable_values_and_decimal_gps(make_jpeg) -> None:
    src = make_jpeg(
        "trip.jpg",
        {
            "0th": {piexif.ImageIFD.Make: b"Cam"},
            "GPS": {
                piexif.GPSIFD.GPSLatitudeRef: b"S",
                piexif.GPSIFD.GPSLatitude: ((33, 1), (30, 1), (0, 1)),
                piexif.GPSIFD.GPSLongitudeRef: b"E",
                piexif.GPSIFD.GPSLongitude: ((151, 1), (15, 1), (0, 1)),
            },
        },
    )
    result = process_image_extract_and_embed(
        src, src.parent / "out", build_exif_field_config({}), write_json=True
    )
    sidecar = json.loads(Path(result["json_path"]).read_text(encoding="utf-8"))

    assert sidecar["0th"]["Make"] == "Cam"
    assert sidecar["GPS"]["LatitudeDecimal"] == -33.5
    assert sidecar["GPS"]["LongitudeDecimal"] == 151.25


def test_output_stem_and_suffix_control_the_output_name(make_jpeg) -> None:
    result = process_image_extract_and_embed(
        make_jpeg("upload_0_IMG.jpg"),
        make_jpeg().parent / "out",
        build_exif_field_config({}),
        stem_suffix="",
        output_stem="IMG_1234",
        write_json=False,
    )

    assert Path(result["output_image"]).name == "IMG_1234.jpg"


def test_unreadable_image_reports_an_error(tmp_path: Path) -> None:
    src = tmp_path / "broken.jpg"
    src.write_bytes(b"not an image")

    result = _export(src, build_exif_field_config({}))

    assert result["error_code"] == "unreadable"
    assert str(tmp_path) not in result["error"]  # no temporary path in what users see


def test_convert_to_degrees_handles_rationals_and_bad_input() -> None:
    assert convert_to_degrees(((10, 1), (30, 1), (36, 1))) == pytest.approx(10.51)  # piexif
    assert convert_to_degrees((10, 30, 36)) == pytest.approx(10.51)
    assert convert_to_degrees(None) is None
    assert convert_to_degrees("garbage") is None


CAPTURE = {
    "0th": {piexif.ImageIFD.Make: b"Apple"},
    "Exif": {piexif.ExifIFD.DateTimeOriginal: b"2021:07:08 09:10:11"},
    "GPS": {
        piexif.GPSIFD.GPSLatitudeRef: b"N",
        piexif.GPSIFD.GPSLatitude: ((45, 1), (0, 1), (0, 1)),
    },
}


@pytest.mark.parametrize("name", ["IMG.heic", "IMG.heif", "screenshot.png"])
def test_capture_date_and_gps_survive_non_jpeg_formats(tmp_path: Path, name: str) -> None:
    # PNG and HEIC go through Pillow; their Exif/GPS sub-IFDs used to be dropped.
    src = tmp_path / name
    Image.new("RGB", (16, 16)).save(src, exif=piexif.dump(CAPTURE))

    result = _export(src, build_exif_field_config({}))
    nested, _, _ = load_exif_nested(Path(result["output_image"]))

    assert result["filesystem_date_set"]
    assert nested["Exif"]["DateTimeOriginal"] == b"2021:07:08 09:10:11"
    assert nested["GPS"]["GPSLatitudeRef"] == b"N"
    assert nested["0th"]["Make"] == b"Apple"


def test_rotated_heic_is_not_rotated_twice(tmp_path: Path) -> None:
    src = tmp_path / "portrait.heic"
    Image.new("RGB", (300, 200)).save(
        src, exif=piexif.dump({"0th": {piexif.ImageIFD.Orientation: 6}})
    )

    out = Path(_export(src, build_exif_field_config({}))["output_image"])

    # pillow-heif decodes upright pixels; the copy must not also carry Orientation=6.
    with Image.open(out) as img:
        assert img.size == (200, 300)
        assert img.getexif().get(piexif.ImageIFD.Orientation, 1) == 1


@pytest.fixture(scope="module")
def srgb_profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


@pytest.mark.parametrize("ext", ["png", "webp", "tiff"])
@pytest.mark.parametrize("with_exif", [False, True], ids=["no-exif", "exif"])
def test_reencoded_copies_keep_their_color_profile(
    tmp_path: Path, srgb_profile: bytes, ext: str, with_exif: bool
) -> None:
    src = tmp_path / f"wide-gamut.{ext}"
    save_kw: dict = {"icc_profile": srgb_profile}
    if with_exif:
        save_kw["exif"] = piexif.dump(
            {"Exif": {piexif.ExifIFD.DateTimeOriginal: b"2021:07:08 09:10:11"}}
        )
    Image.new("RGB", (16, 16), "red").save(src, **save_kw)

    out = Path(_export(src, build_exif_field_config({}))["output_image"])

    with Image.open(out) as img:
        assert img.info.get("icc_profile") == srgb_profile


def test_images_without_a_color_profile_stay_without_one(tmp_path: Path) -> None:
    src = tmp_path / "plain.webp"
    Image.new("RGB", (16, 16), "red").save(src)

    out = Path(_export(src, build_exif_field_config({}))["output_image"])

    with Image.open(out) as img:
        assert not img.info.get("icc_profile")


def _utc(*args: int) -> float:
    return datetime(*args, tzinfo=UTC).timestamp()


@pytest.mark.parametrize(
    ("exif", "expected"),
    [
        # Taken at 16:03 in New York: the same instant wherever it's exported.
        (
            {"Exif": {"DateTimeOriginal": b"2022:08:05 16:03:22", "OffsetTimeOriginal": b"-04:00"}},
            _utc(2022, 8, 5, 20, 3, 22),
        ),
        (
            {"Exif": {"DateTimeOriginal": b"2022:08:05 16:03:22", "OffsetTimeOriginal": b"+05:30"}},
            _utc(2022, 8, 5, 10, 33, 22),
        ),
        # Each date tag uses its own offset tag.
        (
            {
                "Exif": {
                    "DateTimeDigitized": b"2022:08:05 16:03:22",
                    "OffsetTimeDigitized": b"+02:00",
                }
            },
            _utc(2022, 8, 5, 14, 3, 22),
        ),
        (
            {"0th": {"DateTime": b"2022:08:05 16:03:22"}, "Exif": {"OffsetTime": b"+00:00"}},
            _utc(2022, 8, 5, 16, 3, 22),
        ),
        # An unreadable original date falls through to the next date tag.
        (
            {
                "Exif": {
                    "DateTimeOriginal": b"0000:00:00 00:00:00",
                    "DateTimeDigitized": b"2022:08:05 16:03:22",
                    "OffsetTimeDigitized": b"-04:00",
                }
            },
            _utc(2022, 8, 5, 20, 3, 22),
        ),
        # Padding some cameras leave in EXIF strings is ignored.
        (
            {
                "Exif": {
                    "DateTimeOriginal": b"2022:08:05 16:03:22\x00",
                    "OffsetTimeOriginal": b"-04:00\x00",
                }
            },
            _utc(2022, 8, 5, 20, 3, 22),
        ),
    ],
)
def test_capture_timestamp_uses_the_photo_time_zone(exif: dict, expected: float) -> None:
    assert exif_capture_timestamp(exif) == expected


@pytest.mark.parametrize("offset", [None, b"", b"garbage", b"+2:00"])
def test_capture_timestamp_without_a_usable_offset_uses_local_time(offset) -> None:
    exif = {"Exif": {"DateTimeOriginal": b"2022:08:05 16:03:22"}}
    if offset is not None:
        exif["Exif"]["OffsetTimeOriginal"] = offset

    assert exif_capture_timestamp(exif) == datetime(2022, 8, 5, 16, 3, 22).timestamp()


def test_capture_timestamp_is_none_without_a_readable_date() -> None:
    assert exif_capture_timestamp({}) is None
    assert exif_capture_timestamp({"Exif": {"DateTimeOriginal": b"0000:00:00 00:00:00"}}) is None


def test_exported_file_date_follows_the_photo_time_zone(make_jpeg) -> None:
    src = make_jpeg(
        "nyc.jpg",
        {
            "Exif": {
                piexif.ExifIFD.DateTimeOriginal: b"2022:08:05 16:03:22",
                piexif.ExifIFD.OffsetTimeOriginal: b"-04:00",
            }
        },
    )

    result = _export(src, build_exif_field_config({}))

    assert os.path.getmtime(result["output_image"]) == _utc(2022, 8, 5, 20, 3, 22)


GOOGLE_DATE = datetime(2023, 5, 12, 10, 20, 30, tzinfo=UTC)


def _export_with_google_date(src: Path) -> dict:
    return process_image_extract_and_embed(
        src,
        src.parent / "out",
        build_exif_field_config({}),
        write_json=False,
        fallback_date=GOOGLE_DATE,
    )


def _png(path: Path, exif: dict | None = None) -> Path:
    kwargs = {"exif": piexif.dump(exif)} if exif else {}
    Image.new("RGB", (8, 8)).save(path, **kwargs)
    return path


@pytest.mark.parametrize("make", ["jpeg", "png"])
def test_undated_photo_gets_the_fallback_date_in_utc(make, make_jpeg, tmp_path: Path) -> None:
    src = make_jpeg("shot.jpg") if make == "jpeg" else _png(tmp_path / "shot.png")

    result = _export_with_google_date(src)

    nested, _, _ = load_exif_nested(Path(result["output_image"]))
    assert result["capture_date_written"]
    assert nested["Exif"]["DateTimeOriginal"] == b"2023:05:12 10:20:30"
    assert nested["Exif"]["OffsetTimeOriginal"] == b"+00:00"
    assert nested["0th"]["DateTime"] == b"2023:05:12 10:20:30"
    assert os.path.getmtime(result["output_image"]) == GOOGLE_DATE.timestamp()
    with Image.open(src) as before, Image.open(result["output_image"]) as after:
        assert after.tobytes() == before.tobytes()  # no quality lost


@pytest.mark.parametrize("make", ["jpeg", "png"])
def test_fallback_date_never_replaces_a_capture_date(make, make_jpeg, tmp_path: Path) -> None:
    exif = {"Exif": {piexif.ExifIFD.DateTimeOriginal: b"2019:01:02 03:04:05"}}
    src = make_jpeg("dated.jpg", exif) if make == "jpeg" else _png(tmp_path / "dated.png", exif)

    result = _export_with_google_date(src)

    nested, _, _ = load_exif_nested(Path(result["output_image"]))
    assert not result["capture_date_written"]
    assert nested["Exif"]["DateTimeOriginal"] == b"2019:01:02 03:04:05"
    assert "OffsetTimeOriginal" not in nested["Exif"]
    assert os.path.getmtime(result["output_image"]) == datetime(2019, 1, 2, 3, 4, 5).timestamp()


def test_fallback_date_keeps_the_other_tags(make_jpeg) -> None:
    src = make_jpeg("portrait.jpg", {"0th": {piexif.ImageIFD.Orientation: 6}})

    exif = piexif.load(_export_with_google_date(src)["output_image"])

    assert exif["0th"][piexif.ImageIFD.Orientation] == 6
    assert exif["Exif"][piexif.ExifIFD.DateTimeOriginal] == b"2023:05:12 10:20:30"


def test_without_a_fallback_date_an_undated_photo_stays_undated(make_jpeg) -> None:
    result = _export(make_jpeg("shot.jpg"), build_exif_field_config({}))

    assert not result["capture_date_written"]
    assert not piexif.load(result["output_image"])["Exif"]


def test_webp_without_exif_gets_the_date_without_re_encoding(tmp_path: Path) -> None:
    src = tmp_path / "shot.webp"
    Image.effect_noise((32, 32), 64).convert("RGB").save(src, quality=50)

    result = _export_with_google_date(src)

    with Image.open(src) as before, Image.open(result["output_image"]) as after:
        assert after.tobytes() == before.tobytes()
        assert piexif.load(after.info["exif"])["Exif"][piexif.ExifIFD.DateTimeOriginal] == (
            b"2023:05:12 10:20:30"
        )
    assert result["capture_date_written"]


def test_heic_without_exif_stays_an_identical_copy(tmp_path: Path) -> None:
    src = tmp_path / "shot.heic"
    Image.new("RGB", (8, 8)).save(src)

    result = _export_with_google_date(src)

    assert not result["capture_date_written"]
    assert Path(result["output_image"]).read_bytes() == src.read_bytes()
    assert os.path.getmtime(result["output_image"]) != GOOGLE_DATE.timestamp()


@pytest.mark.parametrize("ext", ["png", "webp"])
def test_animations_get_the_date_and_keep_every_frame(tmp_path: Path, ext: str) -> None:
    src = _animation(tmp_path / f"loop.{ext}")

    result = _export_with_google_date(src)

    assert result["capture_date_written"]
    assert _decoded_frames(Path(result["output_image"])) == _decoded_frames(src)


def _animation(path: Path, **save_kw) -> Path:
    frames = [Image.new("RGB", (8, 8), color) for color in ("red", "blue")]
    frames[0].save(path, save_all=True, append_images=frames[1:], lossless=True, **save_kw)
    return path


def _decoded_frames(path: Path) -> list[bytes]:
    with Image.open(path) as img:
        frames = []
        for i in range(getattr(img, "n_frames", 1)):
            img.seek(i)
            frames.append(img.convert("RGBA").tobytes())
        return frames


def _noise(size: tuple[int, int] = (64, 48)) -> Image.Image:
    return Image.effect_noise(size, 64).convert("RGB")


EXIF_WITH_GPS = piexif.dump(CAPTURE)


def _jpeg(path: Path) -> None:
    _noise().save(path, exif=EXIF_WITH_GPS, quality=80)


def _webp_lossy(path: Path) -> None:
    _noise().save(path, exif=EXIF_WITH_GPS, quality=50)


def _webp_lossless(path: Path) -> None:
    _noise().save(path, exif=EXIF_WITH_GPS, lossless=True)


def _png_still(path: Path) -> None:
    _noise().save(path, exif=EXIF_WITH_GPS)


def _tiff(path: Path) -> None:
    _noise().save(path, exif=EXIF_WITH_GPS)


def _heic(path: Path) -> None:
    _noise().save(path, exif=EXIF_WITH_GPS, quality=50)


def _animated_png(path: Path) -> None:
    _animation(path, exif=EXIF_WITH_GPS)


def _animated_webp(path: Path) -> None:
    _animation(path, exif=EXIF_WITH_GPS)


EVERY_FORMAT = {
    "photo.jpg": _jpeg,
    "lossy.webp": _webp_lossy,
    "lossless.webp": _webp_lossless,
    "still.png": _png_still,
    "scan.tiff": _tiff,
    "photo.heic": _heic,
    "loop.png": _animated_png,
    "loop.webp": _animated_webp,
}


@pytest.mark.parametrize("gps", [True, False], ids=["gps-kept", "gps-removed"])
@pytest.mark.parametrize("name", list(EVERY_FORMAT))
def test_export_keeps_every_pixel_of_every_format(tmp_path: Path, name: str, gps: bool) -> None:
    src = tmp_path / name
    EVERY_FORMAT[name](src)

    result = _export(src, build_exif_field_config({"gps_location": gps}))

    out = Path(result["output_image"])
    assert _decoded_frames(out) == _decoded_frames(src)
    nested, _, _ = load_exif_nested(out)
    assert nested["Exif"]["DateTimeOriginal"] == b"2021:07:08 09:10:11"
    assert ("GPSLatitude" in nested.get("GPS", {})) is gps


_STRIP_EXIF = {".png": png_with_exif, ".webp": webp_with_exif, ".heic": heif_with_exif}


@pytest.mark.parametrize("name", ["lossy.webp", "lossless.webp", "still.png", "photo.heic"])
def test_only_the_exif_block_changes(tmp_path: Path, name: str) -> None:
    src = tmp_path / name
    EVERY_FORMAT[name](src)

    out = Path(_export(src, build_exif_field_config({"gps_location": False}))["output_image"])

    # With EXIF taken out of both, the files are identical: every other byte was copied.
    strip = _STRIP_EXIF[src.suffix]
    assert strip(out.read_bytes(), None) == strip(src.read_bytes(), None)
    assert out.stat().st_size <= src.stat().st_size


def test_removing_every_tag_from_a_webp_does_not_re_encode_it(tmp_path: Path) -> None:
    src = tmp_path / "gps_only.webp"
    gps_only = {"GPS": CAPTURE["GPS"]}
    _noise().save(src, exif=piexif.dump(gps_only), quality=50)

    out = Path(_export(src, build_exif_field_config({"gps_location": False}))["output_image"])

    with Image.open(out) as img:
        assert "exif" not in img.info
    assert _decoded_frames(out) == _decoded_frames(src)
    assert out.stat().st_size < src.stat().st_size


def test_heic_keeps_the_orientation_stored_in_its_exif(tmp_path: Path) -> None:
    src = tmp_path / "IMG.heic"
    _noise().save(src, exif=piexif.dump({**CAPTURE, "0th": {piexif.ImageIFD.Orientation: 1}}))
    # Like an iPhone photo: the rotation is in the file's boxes and, again, in its EXIF.
    # Pillow reads the EXIF with Orientation reset to 1; the copy must keep the stored 6.
    rotated = piexif.dump({**CAPTURE, "0th": {piexif.ImageIFD.Orientation: 6}})
    src.write_bytes(heif_with_exif(src.read_bytes(), exif_tiff_block(rotated)))

    out = Path(_export(src, build_exif_field_config({"gps_location": False}))["output_image"])

    stored = piexif.load(b"Exif\x00\x00" + (heif_exif(out.read_bytes()) or b""))
    assert stored["0th"][piexif.ImageIFD.Orientation] == 6
    assert _decoded_frames(out) == _decoded_frames(src)


def test_photo_that_cannot_be_written_losslessly_is_not_exported(tmp_path: Path) -> None:
    src = tmp_path / "scan.tiff"
    dated = {"0th": {piexif.ImageIFD.DateTime: b"2021:07:08 09:10:11"}}
    _noise().save(src, exif=piexif.dump(dated), compression="jpeg")

    result = _export(src, build_exif_field_config({}))

    assert "error" in result
    assert not (tmp_path / "out" / "scan_exif.tiff").exists()
