"""Local uploads, job result pages and file/ZIP downloads."""

from __future__ import annotations

from pathlib import Path

from flask import (
    Blueprint,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

from ...core.exif import process_image_extract_and_embed
from ...core.filenames import safe_filename, unique_name
from ...core.jobs import (
    get_job_dir,
    is_image_file,
    iter_job_zip,
    list_job_files,
    load_failures,
    move_to_date_folder,
    new_job,
    record_failures,
    resolve_job_file,
    staged_file,
)
from ...core.metadata_fields import load_user_exif_field_config
from ...settings import settings
from ..forms import parse_bool, parse_stem_suffix, sanitize_relative_path
from ..i18n import t, tn

bp = Blueprint("jobs", __name__)


def categorize_job_files(names: list[str]) -> dict[str, list[str]]:
    """Split output names into images, videos, JSON sidecars, and other."""
    groups: dict[str, list[str]] = {"images": [], "videos": [], "jsons": [], "others": []}
    for n in names:
        suf = Path(n).suffix.lower()
        if suf == ".json":
            groups["jsons"].append(n)
        elif suf in settings.SUPPORTED_FORMATS:
            groups["images"].append(n)
        elif suf in settings.VIDEO_FORMATS:
            groups["videos"].append(n)
        else:
            groups["others"].append(n)
    return groups


@bp.post("/upload")
def upload():
    """
    Restore dates on local photos and write them into an output job folder.

    The browser sends a large selection in chunks, so no request exceeds MAX_UPLOAD_MB: the
    first creates the job, later ones pass its job_id plus the offset of their first file in
    the whole selection. A plain form POST (no job_id) processes everything in one job.
    Files over the size limit stay in the browser; their names come as too_large, so the
    result page lists them with the files that failed here.
    """
    wants_json = (
        "application/json" in (request.headers.get("Accept") or "").lower()
        and request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )

    file_list = request.files.getlist("file")
    if not file_list:
        if wants_json:
            return jsonify({"ok": False, "detail": "No file was uploaded."}), 400
        flash(t("flash.no_file"), "error")
        return redirect(url_for("home.index"))

    offset = request.form.get("offset", "0")
    if not offset.isdecimal():  # isdigit() also accepts "²", which int() rejects
        return jsonify({"ok": False, "detail": "offset must be a non-negative integer"}), 400
    requested_job = request.form.get("job_id")
    existing_job = get_job_dir(requested_job) if requested_job else None
    if requested_job and existing_job is None:
        return jsonify({"ok": False, "detail": "Unknown job"}), 404

    stem_suffix = parse_stem_suffix(request.form.get("stem_suffix"))
    include_json = parse_bool(request.form.get("include_json"))
    sort_by_date = parse_bool(request.form.get("sort_by_date"), default=False)

    rows: list[tuple] = []
    form_rels = request.form.getlist("relative_paths")
    for i, f in enumerate(file_list):
        if not f.filename:
            continue
        rel = form_rels[i] if i < len(form_rels) else (f.filename or "")
        safe_rel = sanitize_relative_path(rel)
        if not safe_rel:  # path traversal or empty segments: keep the file, drop its folders
            safe_rel = safe_filename(rel.replace("\\", "/").rsplit("/", 1)[-1])
            if not safe_rel:
                continue
        name = Path(safe_rel).name
        if not is_image_file(Path(name)):
            continue
        rows.append((f, name, safe_rel))

    if not rows:
        if wants_json:
            return jsonify({"ok": False, "detail": "No supported images."}), 400
        flash(t("flash.no_supported_images"), "error")
        return redirect(url_for("home.index"))

    if requested_job and existing_job is not None:
        job, job_out = requested_job, existing_job
    else:
        job, job_out = new_job()
    job_out_res = job_out.resolve()
    field_config = load_user_exif_field_config(settings.metadata_preferences_path)

    processed = 0
    failures = [
        {"name": name, "error": t("job.too_large", limit=settings.max_upload_mb)}
        for name in request.form.getlist("too_large")
    ]
    out_payload: list[dict[str, str | None]] = []
    for i, (f, name, safe_rel) in enumerate(rows, start=int(offset)):
        # Sorted exports ignore the source folders: the date decides where a file goes.
        out_subdir = job_out if sort_by_date else job_out / Path(safe_rel).parent
        stem = Path(name).stem
        wanted_name = safe_filename(f"{stem}{stem_suffix}{Path(name).suffix}")
        out_name = unique_name(out_subdir, wanted_name)
        with staged_file(job, i, name) as dest:
            f.save(dest)
            result = process_image_extract_and_embed(
                dest,
                out_subdir,
                field_config,
                stem_suffix="",
                output_stem=Path(out_name).stem,
                write_json=include_json,
            )
        if result.get("error"):
            error = (
                t("job.unreadable") if result.get("error_code") == "unreadable" else result["error"]
            )
            failures.append({"name": safe_rel, "error": error})
            continue
        processed += 1
        output_image = Path(result["output_image"])
        json_path = Path(result["json_path"]) if result.get("json_path") else None
        if sort_by_date and result.get("filesystem_date_set"):
            output_image = move_to_date_folder(
                job_out, output_image, json_path, stem=Path(wanted_name).stem
            )
            json_path = output_image.with_name(f"{output_image.name}.json") if json_path else None
        rel_img = output_image.resolve().relative_to(job_out_res).as_posix()
        rel_json = json_path.resolve().relative_to(job_out_res).as_posix() if json_path else None
        out_payload.append(
            {
                "relative_path": rel_img,
                "json_relative_path": rel_json,
                "image_url": url_for("jobs.serve_file", job_id=job, filename=rel_img),
                "json_url": (
                    url_for("jobs.serve_file", job_id=job, filename=rel_json) if rel_json else None
                ),
            }
        )

    record_failures(job, failures)
    errors = [f"{f['name']}: {f['error']}" for f in failures]
    if processed == 0:
        if wants_json:
            detail = errors[0] if errors else "Processing failed."
            return jsonify(
                {"ok": False, "job_id": job, "processed": 0, "errors": errors, "detail": detail}
            ), 400
        flash(" ".join([t("flash.processing_failed"), *errors[:1]]), "error")
        return redirect(url_for("home.index"))

    session["last_job"] = job
    if wants_json:
        return jsonify(
            {
                "ok": True,
                "job_id": job,
                "job_url": url_for("jobs.result", job_id=job),
                "processed": processed,
                "errors": errors,
                "files": out_payload,
            }
        )

    msg = tn("flash.upload_done", processed)
    if errors:
        msg += " " + tn("flash.upload_partly_failed", len(errors))
    flash(msg, "success")
    return redirect(url_for("jobs.result", job_id=job))


@bp.get("/job/<job_id>")
def result(job_id: str):
    base = get_job_dir(job_id)
    if base is None:
        flash(t("flash.job_expired"), "error")
        return redirect(url_for("home.index"))
    names = list_job_files(base)
    groups = categorize_job_files(names)
    failures = load_failures(job_id)

    def _items(ns: list[str]) -> list[dict[str, str]]:
        return [{"name": n, "label": n} for n in ns]

    return render_template(
        "job.html",
        job_id=job_id,
        failed=max(request.args.get("failed", 0, type=int), len(failures), 0),
        failures=failures,
        file_count=len(names),
        image_files=_items(groups["images"]),
        video_files=_items(groups["videos"]),
        json_files=_items(groups["jsons"]),
        other_files=_items(groups["others"]),
    )


@bp.get("/files/<job_id>/<path:filename>")
def serve_file(job_id: str, filename: str):
    base = get_job_dir(job_id)
    if base is None:
        return "Not found", 404
    path = resolve_job_file(base, filename)
    if path is None or not path.is_file():
        return "Not found", 404
    rel = path.relative_to(base.resolve()).as_posix()
    return send_from_directory(base, rel, as_attachment=True)


@bp.get("/job/<job_id>/download-all")
def download_zip(job_id: str):
    base = get_job_dir(job_id)
    if base is None:
        return "Not found", 404
    if not list_job_files(base):
        return "No files", 404
    # Streamed so the download starts at once, however large the job is.
    return Response(
        (chunk for chunk in iter_job_zip(base) if chunk),
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="hicpicnunc-{job_id[:8]}.zip"'},
    )
