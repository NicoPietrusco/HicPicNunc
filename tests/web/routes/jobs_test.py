"""Tests for hicpicnunc.web.routes.jobs."""

from __future__ import annotations

import io
import zipfile

import piexif
import pytest

from hicpicnunc.web.routes.jobs import categorize_job_files

AJAX = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}


def _upload(client, files: list[tuple[bytes, str]], **form: str | list[str]):
    data: dict = {"file": [(io.BytesIO(b), name) for b, name in files], **form}
    return client.post("/upload", data=data, headers=AJAX)


def test_upload_returns_download_links(client, make_jpeg) -> None:
    src = make_jpeg(
        "IMG_1.jpg", {"Exif": {piexif.ExifIFD.DateTimeOriginal: b"2020:01:01 10:00:00"}}
    )

    body = _upload(client, [(src.read_bytes(), "IMG_1.jpg")], stem_suffix="_exif").get_json()

    assert body["ok"] and body["processed"] == 1
    assert body["files"][0]["relative_path"] == "IMG_1_exif.jpg"
    assert body["files"][0]["json_relative_path"] == "IMG_1_exif.jpg.json"  # sidecar on by default
    assert client.get(body["files"][0]["image_url"]).status_code == 200


def _dated_jpeg(make_jpeg, name: str, taken: bytes) -> bytes:
    return make_jpeg(name, {"Exif": {piexif.ExifIFD.DateTimeOriginal: taken}}).read_bytes()


def test_upload_sorted_by_date_goes_into_year_month_folders(client, make_jpeg) -> None:
    may = _dated_jpeg(make_jpeg, "IMG_1234.jpg", b"2023:05:17 10:00:00")
    june = _dated_jpeg(make_jpeg, "IMG_1234.jpg", b"2023:06:01 10:00:00")
    undated = make_jpeg("plain.jpg").read_bytes()

    body = _upload(
        client,
        [
            (may, "IMG_1234.jpg"),
            (may, "IMG_1234.jpg"),
            (june, "IMG_1234.jpg"),
            (undated, "plain.jpg"),
        ],
        relative_paths=["a/IMG_1234.jpg", "b/IMG_1234.jpg", "IMG_1234.jpg", "plain.jpg"],
        sort_by_date="1",
        include_json="1",
    ).get_json()

    paths = sorted(f["relative_path"] for f in body["files"])
    assert paths == [
        "2023/05/IMG_1234 (2).jpg",
        "2023/05/IMG_1234.jpg",
        "2023/06/IMG_1234.jpg",
        "plain.jpg",
    ]
    sidecars = sorted(f["json_relative_path"] for f in body["files"])
    assert "2023/05/IMG_1234 (2).jpg.json" in sidecars
    for f in body["files"]:
        assert client.get(f["image_url"]).status_code == 200
        assert client.get(f["json_url"]).status_code == 200


def test_sorted_name_only_clashes_within_its_folder(client, make_jpeg) -> None:
    undated = make_jpeg("IMG_1.jpg").read_bytes()
    may = _dated_jpeg(make_jpeg, "IMG_1.jpg", b"2023:05:17 10:00:00")

    body = _upload(
        client,
        [(undated, "IMG_1.jpg"), (may, "IMG_1.jpg")],
        relative_paths=["a/IMG_1.jpg", "b/IMG_1.jpg"],
        sort_by_date="1",
        include_json="1",
    ).get_json()

    files = sorted((f["relative_path"], f["json_relative_path"]) for f in body["files"])
    assert files == [
        ("2023/05/IMG_1.jpg", "2023/05/IMG_1.jpg.json"),
        ("IMG_1.jpg", "IMG_1.jpg.json"),
    ]


def test_upload_is_flat_without_sorting(client, make_jpeg) -> None:
    may = _dated_jpeg(make_jpeg, "IMG_1234.jpg", b"2023:05:17 10:00:00")

    body = _upload(client, [(may, "IMG_1234.jpg")], include_json="false").get_json()

    assert [f["relative_path"] for f in body["files"]] == ["IMG_1234.jpg"]


def test_sorted_files_cannot_be_reached_with_traversal(client, make_jpeg) -> None:
    may = _dated_jpeg(make_jpeg, "IMG_1.jpg", b"2023:05:17 10:00:00")
    body = _upload(client, [(may, "IMG_1.jpg")], sort_by_date="1", include_json="0").get_json()

    assert client.get(f"/files/{body['job_id']}/2023/05/IMG_1.jpg").status_code == 200
    assert client.get(f"/files/{body['job_id']}/2023/../../x.jpg").status_code == 404
    assert client.get(f"/files/{body['job_id']}/%2e%2e/2023/05/IMG_1.jpg").status_code == 404


def test_sorted_zip_contains_the_folders(client, make_jpeg) -> None:
    may = _dated_jpeg(make_jpeg, "IMG_1234.jpg", b"2023:05:17 10:00:00")
    body = _upload(client, [(may, "IMG_1234.jpg")], sort_by_date="1", include_json="0").get_json()

    archive = zipfile.ZipFile(io.BytesIO(client.get(f"/job/{body['job_id']}/download-all").data))

    assert archive.namelist() == ["2023/05/IMG_1234.jpg"]


def test_folder_upload_keeps_the_folder_structure(client, make_jpeg) -> None:
    src = make_jpeg().read_bytes()

    body = _upload(
        client,
        [(src, "a.jpg"), (src, "b.jpg")],
        relative_paths=["trip/day1/a.jpg", "trip/b.jpg"],
        include_json="false",
    ).get_json()

    assert sorted(f["relative_path"] for f in body["files"]) == ["trip/b.jpg", "trip/day1/a.jpg"]


def test_folder_upload_keeps_original_folder_and_file_names(client, make_jpeg) -> None:
    src = make_jpeg().read_bytes()

    body = _upload(
        client,
        [(src, "a.jpg"), (src, "b.jpg"), (src, "c.jpg")],
        relative_paths=[
            "Vacanze 2019/Perù – giorno 1.jpg",
            "Vacanze 2019/東京タワー.jpg",
            "Vacanze 2019/perù – GIORNO 1.JPG",
        ],
        include_json="false",
    ).get_json()

    files = {f["relative_path"]: f for f in body["files"]}
    assert set(files) == {
        "Vacanze 2019/Perù – giorno 1.jpg",
        "Vacanze 2019/東京タワー.jpg",
        "Vacanze 2019/perù – GIORNO 1 (2).JPG",  # same name ignoring case: numbered
    }
    download = client.get(files["Vacanze 2019/東京タワー.jpg"]["image_url"])
    assert download.status_code == 200
    assert "filename*=UTF-8''" in download.headers["Content-Disposition"]


def test_upload_leaves_no_staged_copies(client, make_jpeg, data_dir) -> None:
    _upload(client, [(make_jpeg().read_bytes(), "IMG.jpg"), (b"broken", "bad.jpg")])

    assert list((data_dir / "data" / "uploads").iterdir()) == []


def test_chunked_upload_lands_in_one_job(client, make_jpeg) -> None:
    src = make_jpeg().read_bytes()

    first = _upload(client, [(src, "a.jpg")], relative_paths=["trip/a.jpg"]).get_json()
    second = _upload(
        client,
        [(src, "a.jpg")],
        relative_paths=["trip/a.jpg"],
        job_id=first["job_id"],
        offset="1",
    ).get_json()

    assert second["job_id"] == first["job_id"]
    page = client.get(first["job_url"]).get_data(as_text=True)
    assert "trip/a.jpg" in page
    assert "trip/a (2).jpg" in page  # same name as in the first chunk: numbered


def test_failed_chunk_still_returns_its_job(client) -> None:
    body = _upload(client, [(b"not really a jpeg", "broken.jpg")]).get_json()

    assert body["ok"] is False
    assert client.get(f"/job/{body['job_id']}").status_code == 200


def test_upload_rejects_unknown_jobs(client, make_jpeg) -> None:
    resp = _upload(
        client,
        [(make_jpeg().read_bytes(), "IMG.jpg")],
        job_id="0f8fad5b-d9cb-469f-a165-70867728950e",
    )

    assert resp.status_code == 404


@pytest.mark.parametrize("offset", ["-1", "two", ""])
def test_upload_rejects_invalid_offsets(client, make_jpeg, offset: str) -> None:
    resp = _upload(client, [(make_jpeg().read_bytes(), "IMG.jpg")], offset=offset)

    assert resp.status_code == 400


def test_upload_rejects_unsupported_files(client) -> None:
    resp = _upload(client, [(b"GIF89a", "anim.gif")])

    assert resp.status_code == 400
    assert resp.get_json()["detail"] == "No supported images."


def test_upload_without_files_redirects_home_for_html_forms(client) -> None:
    resp = client.post("/upload", data={})

    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/")


def test_upload_reports_images_that_cannot_be_processed(client) -> None:
    resp = _upload(client, [(b"not really a jpeg", "broken.jpg")])

    assert resp.status_code == 400
    assert resp.get_json()["errors"][0].startswith("broken.jpg:")


def test_result_page_lists_the_job_files(client, make_jpeg) -> None:
    body = _upload(client, [(make_jpeg().read_bytes(), "IMG.jpg")], include_json="false").get_json()

    page = client.get(body["job_url"]).get_data(as_text=True)

    assert "IMG.jpg" in page
    assert f"/job/{body['job_id']}/download-all" in page


def test_result_page_lists_the_files_that_failed(client, make_jpeg, monkeypatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "20")
    src = make_jpeg().read_bytes()
    first = _upload(
        client,
        [(src, "a.jpg"), (b"not really a jpeg", "broken.jpg")],
        relative_paths=["trip/a.jpg", "trip/broken.jpg"],
        too_large=["trip/panorama.tif"],
    ).get_json()
    _upload(
        client,
        [(b"not a jpeg either", "c.jpg")],
        relative_paths=["trip/c.jpg"],
        job_id=first["job_id"],
        offset="2",
    )

    page = client.get(first["job_url"]).get_data(as_text=True)  # no ?failed=: counted here

    assert "3 items couldn" in page
    assert "trip/panorama.tif</span> — larger than the 20 MB limit" in page
    assert "trip/broken.jpg</span> — not a readable image" in page
    assert "trip/c.jpg</span>" in page


@pytest.mark.parametrize(
    ("query", "notice"),
    [
        ("?failed=2", "2 items couldn"),
        ("?failed=1", "1 item couldn"),
        ("", None),
        ("?failed=-3", None),
    ],
)
def test_result_page_reports_items_that_failed(client, make_jpeg, query: str, notice) -> None:
    body = _upload(client, [(make_jpeg().read_bytes(), "IMG.jpg")], include_json="false").get_json()

    page = client.get(body["job_url"] + query).get_data(as_text=True)

    if notice:
        assert notice in page
    else:
        assert "couldn’t be saved" not in page


@pytest.mark.parametrize("job_id", ["..", "not-a-uuid", "00000000-0000-0000-0000-000000000000"])
def test_unknown_jobs_are_not_served(client, job_id: str) -> None:
    assert client.get(f"/job/{job_id}").status_code == 302
    assert client.get(f"/job/{job_id}/download-all").status_code == 404
    assert client.get(f"/files/{job_id}/x.jpg").status_code == 404


def test_files_outside_the_job_are_not_served(client, make_jpeg) -> None:
    job_id = _upload(client, [(make_jpeg().read_bytes(), "IMG.jpg")]).get_json()["job_id"]

    assert client.get(f"/files/{job_id}/../../settings/x.json").status_code == 404
    assert client.get(f"/files/{job_id}/missing.jpg").status_code == 404


def test_zip_download_accepts_capture_dates_before_1980(client, make_jpeg) -> None:
    src = make_jpeg(
        "old_scan.jpg", {"Exif": {piexif.ExifIFD.DateTimeOriginal: b"1975:06:01 12:00:00"}}
    )
    job_id = _upload(client, [(src.read_bytes(), src.name)], include_json="false").get_json()[
        "job_id"
    ]

    download = client.get(f"/job/{job_id}/download-all")

    assert download.status_code == 200
    assert f'filename="hicpicnunc-{job_id[:8]}.zip"' in download.headers["Content-Disposition"]
    assert zipfile.ZipFile(io.BytesIO(download.data)).namelist() == ["old_scan.jpg"]


def test_result_page_lists_files_by_name(client, data_dir) -> None:
    job_id = "0f8fad5b-d9cb-469f-a165-70867728950e"
    job_dir = data_dir / "data" / "outputs" / job_id
    job_dir.mkdir(parents=True)
    for name in ("IMG_0100", "IMG_0000", "IMG_0010", "IMG_0001"):
        (job_dir / f"{name}.jpg").write_bytes(b"x")

    page = client.get(f"/job/{job_id}").get_data(as_text=True)
    positions = [page.index(f">IMG_{n}.jpg<") for n in ("0000", "0001", "0010", "0100")]

    assert positions == sorted(positions)


def test_categorize_job_files() -> None:
    assert categorize_job_files(["a.jpg", "a.jpg.json", "notes.txt", "b.HEIC", "clip.MOV"]) == {
        "images": ["a.jpg", "b.HEIC"],
        "videos": ["clip.MOV"],
        "jsons": ["a.jpg.json"],
        "others": ["notes.txt"],
    }


def test_result_page_lists_videos_separately(client, data_dir) -> None:
    job_id = "0f8fad5b-d9cb-469f-a165-70867728950e"
    job_dir = data_dir / "data" / "outputs" / job_id
    job_dir.mkdir(parents=True)
    (job_dir / "IMG_1.jpg").write_bytes(b"x")
    (job_dir / "VID_1.mp4").write_bytes(b"x")

    page = " ".join(client.get(f"/job/{job_id}").get_data(as_text=True).split())

    assert "files: 1 image, 1 video" in page
    assert '<h3 class="job-section-title">Videos</h3>' in page
    assert ">VID_1.mp4<" in page
