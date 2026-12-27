"""Tests for hicpicnunc.web.routes.home."""

from __future__ import annotations

import json


def test_index_renders_saved_preferences(client) -> None:
    client.post("/api/metadata-preferences", json={"preferences": {"gps_location": False}})

    page = client.get("/").get_data(as_text=True)

    assert 'id="metadata-gps-location" checked' not in page
    assert 'id="metadata-camera-details" checked' in page


def test_index_gives_the_local_upload_its_limits(client, monkeypatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "20")

    page = client.get("/").get_data(as_text=True)

    assert "window.__MAX_UPLOAD_BYTES__ = 20971520;" in page
    assert '".heic"' in page and '".jpg"' in page
    assert 'id="local-progress"' in page


def test_preferences_are_saved_to_disk(client, data_dir) -> None:
    resp = client.post(
        "/api/metadata-preferences", json={"preferences": {"camera_details": False, "x": 1}}
    )

    assert resp.get_json() == {
        "ok": True,
        "preferences": {
            "camera_details": False,
            "gps_location": True,
            "include_json": False,
            "sort_by_date": False,
            "write_google_date": True,
        },
    }
    saved = json.loads((data_dir / "settings" / "metadata_preferences.json").read_text())
    assert saved["camera_details"] is False


def test_preferences_must_be_an_object(client) -> None:
    assert client.post("/api/metadata-preferences", json={"preferences": []}).status_code == 400
    assert client.post("/api/metadata-preferences", data="nope").status_code == 400
