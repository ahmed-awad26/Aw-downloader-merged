"""
AW Downloader Web UI — Flask server.

Exposes every CLI feature (start / pause / resume / stop / resume-last /
delete folder / update / settings / system info / browse files) as JSON
endpoints, plus a Server-Sent Events stream of live download progress.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Generator, Optional

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
    send_from_directory,
)

from . import utils
from .jobs import JobManager

WEBUI_DIR = Path(__file__).resolve().parent
SCRIPT_DIR = WEBUI_DIR.parent


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=str(WEBUI_DIR / "templates"),
        static_folder=str(WEBUI_DIR / "static"),
    )
    app.config["JSON_SORT_KEYS"] = False
    manager = JobManager()
    app.config["MANAGER"] = manager

    # ── Pages ───────────────────────────────────────────────
    @app.get("/")
    def index() -> Any:
        return render_template(
            "index.html",
            version=utils.system_info().get("version", "3.1"),
        )

    @app.get("/healthz")
    def healthz() -> Any:
        return jsonify({"ok": True, "ts": time.time()})

    # ── URL handling ────────────────────────────────────────
    @app.post("/api/url/detect")
    def url_detect() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        url = (data.get("url") or "").strip()
        if not url:
            return jsonify({"ok": False, "error": "url required"}), 400
        url_type = utils.detect_url_type(url)
        canon = utils.normalize_yt_url(url) if url_type in ("channel", "playlist", "video") else url
        target = utils.derive_target_name(canon, url_type)
        return jsonify({
            "ok": True,
            "url": url,
            "canonical_url": canon,
            "url_type": url_type,
            "url_type_label": utils.URL_TYPE_LABELS.get(url_type, url_type),
            "target_name": target,
            "is_filehost": url_type in utils.FILE_HOST_TYPES,
            "is_channel": url_type == "channel",
        })

    @app.post("/api/url/probe")
    def url_probe() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        url = (data.get("url") or "").strip()
        if not url:
            return jsonify({"ok": False, "error": "url required"}), 400
        return jsonify(utils.probe_file(url))

    @app.post("/api/url/metadata")
    def url_metadata() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        url = (data.get("url") or "").strip()
        if not url:
            return jsonify({"ok": False, "error": "url required"}), 400
        return jsonify(utils.yt_metadata(url))

    @app.post("/api/url/playlists")
    def url_playlists() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        url = (data.get("url") or "").strip()
        if not url:
            return jsonify({"ok": False, "error": "url required"}), 400
        return jsonify({"ok": True, "playlists": utils.yt_playlists_for_channel(url)})

    # ── Jobs ────────────────────────────────────────────────
    @app.get("/api/jobs")
    def jobs_list() -> Any:
        return jsonify({"ok": True, "jobs": _manager().list_jobs()})

    @app.post("/api/jobs")
    def jobs_create() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        try:
            job = _manager().create(
                url=data.get("url", ""),
                url_type=data.get("url_type") or utils.detect_url_type(data.get("url", "")),
                quality=data.get("quality") or "best",
                mode=data.get("mode") or "single",
                custom_playlist_url=data.get("custom_playlist_url"),
                override_name=data.get("target_name"),
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "job": job.to_dict()})

    @app.get("/api/jobs/<job_id>")
    def jobs_get(job_id: str) -> Any:
        j = _manager().get_dict(job_id)
        if not j:
            return jsonify({"ok": False, "error": "not found"}), 404
        return jsonify({"ok": True, "job": j})

    @app.post("/api/jobs/<job_id>/pause")
    def jobs_pause(job_id: str) -> Any:
        return jsonify({"ok": _manager().pause(job_id)})

    @app.post("/api/jobs/<job_id>/resume")
    def jobs_resume(job_id: str) -> Any:
        return jsonify({"ok": _manager().resume(job_id)})

    @app.post("/api/jobs/<job_id>/stop")
    def jobs_stop(job_id: str) -> Any:
        return jsonify({"ok": _manager().stop(job_id)})

    @app.post("/api/jobs/resume-last")
    def jobs_resume_last() -> Any:
        job = _manager().resume_last()
        if not job:
            return jsonify({"ok": False, "error": "no previous session found"}), 404
        return jsonify({"ok": True, "job": job.to_dict()})

    @app.get("/api/jobs/<job_id>/log")
    def jobs_log(job_id: str) -> Any:
        j = _manager().get(job_id)
        if not j:
            return jsonify({"ok": False, "error": "not found"}), 404
        path = Path(j.log_path)
        tail = int(request.args.get("tail", "300"))
        text = ""
        if path.exists():
            try:
                with path.open("r", encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()[-tail:]
                text = "".join(lines)
            except Exception as exc:
                return jsonify({"ok": False, "error": str(exc)}), 500
        return jsonify({"ok": True, "log": text, "path": str(path)})

    # ── SSE streams ────────────────────────────────────────
    @app.get("/api/stream")
    def stream_global() -> Any:
        return _sse_stream(_manager(), None)

    @app.get("/api/jobs/<job_id>/stream")
    def stream_job(job_id: str) -> Any:
        if not _manager().get(job_id):
            return jsonify({"ok": False, "error": "not found"}), 404
        return _sse_stream(_manager(), job_id)

    # ── System info / update / settings ────────────────────
    @app.get("/api/system/info")
    def sys_info() -> Any:
        return jsonify({"ok": True, "info": utils.system_info()})

    @app.get("/api/system/doctor")
    def sys_doctor() -> Any:
        return jsonify({"ok": True, "doctor": utils.doctor()})

    @app.post("/api/system/repair")
    def sys_repair() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        tools = data.get("tools") or None
        if tools is not None and not isinstance(tools, list):
            return jsonify({"ok": False, "error": "tools must be a list"}), 400
        return jsonify(utils.repair(tools))

    @app.post("/api/system/update")
    def sys_update() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        do_pkg = bool(data.get("packages", False))
        do_git = bool(data.get("git", False))
        out_lines = []
        rc_overall = 0

        def run(cmd: list, label: str) -> None:
            nonlocal rc_overall
            out_lines.append(f"$ {' '.join(cmd)}")
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                out_lines.append(proc.stdout.strip()[-2000:])
                if proc.stderr.strip():
                    out_lines.append(proc.stderr.strip()[-2000:])
                if proc.returncode != 0:
                    rc_overall = proc.returncode
                    out_lines.append(f"# {label} exited with {proc.returncode}")
            except FileNotFoundError as exc:
                rc_overall = 127
                out_lines.append(f"# {label} not available: {exc}")
            except subprocess.TimeoutExpired:
                rc_overall = 124
                out_lines.append(f"# {label} timed out")

        # yt-dlp
        pip_cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"]
        run(pip_cmd, "pip yt-dlp")

        if do_pkg:
            if shutil.which("pkg"):
                run(["pkg", "upgrade", "-y"], "pkg upgrade")
            elif shutil.which("apt-get"):
                run(["apt-get", "update"], "apt-get update")
            else:
                out_lines.append("# package manager not detected — skipped")

        if do_git:
            if (SCRIPT_DIR / ".git").exists() and shutil.which("git"):
                run(["git", "-C", str(SCRIPT_DIR), "pull", "--rebase"], "git pull")
            else:
                out_lines.append("# no git repo present — skipped")

        return jsonify({
            "ok": rc_overall == 0,
            "exit_code": rc_overall,
            "log": "\n".join(out_lines),
            "yt_dlp_version": utils.tool_version("yt-dlp"),
        })

    @app.get("/api/settings")
    def settings_get() -> Any:
        return jsonify({"ok": True, "config": utils.read_config(),
                        "download_root": str(utils.get_download_root())})

    @app.post("/api/settings")
    def settings_post() -> Any:
        data = request.get_json(force=True, silent=True) or {}
        new_root = (data.get("download_root") or "").strip()
        if not new_root:
            return jsonify({"ok": False, "error": "download_root required"}), 400
        try:
            p = utils.set_download_root(new_root)
        except (PermissionError, OSError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "download_root": str(p)})

    # ── Folders / files / latest-report ────────────────────
    @app.get("/api/folders")
    def folders_list() -> Any:
        return jsonify({"ok": True, "folders": utils.list_folders()})

    @app.delete("/api/folders/<path:folder>")
    def folder_delete(folder: str) -> Any:
        root = utils.get_download_root().resolve()
        target = (root / folder).resolve()
        if not str(target).startswith(str(root)):
            return jsonify({"ok": False, "error": "path traversal blocked"}), 400
        if not target.exists():
            return jsonify({"ok": False, "error": "not found"}), 404
        shutil.rmtree(target)
        return jsonify({"ok": True})

    @app.get("/api/folders/<path:folder>/files")
    def folder_files(folder: str) -> Any:
        root = utils.get_download_root().resolve()
        target = (root / folder).resolve()
        if not str(target).startswith(str(root)) or not target.exists():
            return jsonify({"ok": False, "error": "not found"}), 404
        return jsonify({"ok": True, "files": utils.list_files_in_folder(target)})

    @app.get("/api/folders/<path:folder>/file")
    def folder_file_download(folder: str) -> Any:
        rel = request.args.get("path") or ""
        if not rel:
            return jsonify({"ok": False, "error": "path query required"}), 400
        root = utils.get_download_root().resolve()
        base = (root / folder).resolve()
        target = (base / rel).resolve()
        if not str(target).startswith(str(base)) or not target.is_file():
            return jsonify({"ok": False, "error": "not found"}), 404
        return send_file(str(target), as_attachment=True)

    @app.get("/api/folders/<path:folder>/latest-report")
    def folder_report(folder: str) -> Any:
        root = utils.get_download_root().resolve()
        target = (root / folder).resolve()
        report = target / "latest_report.txt"
        if not report.exists():
            return jsonify({"ok": False, "error": "no report"}), 404
        return jsonify({
            "ok": True,
            "report": report.read_text(encoding="utf-8", errors="replace"),
        })

    @app.get("/api/folders/<path:folder>/logs")
    def folder_logs(folder: str) -> Any:
        root = utils.get_download_root().resolve()
        target = (root / folder).resolve()
        if not str(target).startswith(str(root)) or not target.exists():
            return jsonify({"ok": False, "error": "not found"}), 404
        logs = []
        for f in sorted(target.glob("download_*.log"), reverse=True):
            logs.append({
                "name": f.name,
                "size": f.stat().st_size,
                "size_human": utils.fmt_size(f.stat().st_size),
                "mtime": int(f.stat().st_mtime),
            })
        return jsonify({"ok": True, "logs": logs})

    # ── Static helpers ─────────────────────────────────────
    @app.get("/favicon.ico")
    def favicon() -> Any:
        return send_from_directory(WEBUI_DIR / "static", "favicon.svg",
                                   mimetype="image/svg+xml")

    return app


def _manager() -> JobManager:
    from flask import current_app
    return current_app.config["MANAGER"]


def _sse_stream(manager: JobManager, job_id: Optional[str]) -> Response:
    q = manager.subscribe(job_id)

    def gen() -> Generator[str, None, None]:
        # Initial snapshot
        try:
            if job_id:
                snap = manager.get_dict(job_id)
                if snap:
                    yield _sse_format({"kind": "snapshot", "job": snap})
            else:
                yield _sse_format({"kind": "snapshot", "jobs": manager.list_jobs()})
            heartbeat = time.time()
            while True:
                try:
                    msg = q.get(timeout=15)
                    yield _sse_format(msg)
                except queue.Empty:
                    yield ": keepalive\n\n"
                    heartbeat = time.time()
        finally:
            manager.unsubscribe(q, job_id)

    resp = Response(gen(), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


def _sse_format(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="AW Downloader Web UI")
    parser.add_argument("--host", default=os.environ.get("AWDL_WEB_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AWDL_WEB_PORT", "8765")))
    parser.add_argument("--debug", action="store_true", default=bool(os.environ.get("AWDL_WEB_DEBUG")))
    args = parser.parse_args()
    app = create_app()
    print(f"  AW Downloader Web UI  →  http://{args.host}:{args.port}", flush=True)
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)


if __name__ == "__main__":
    main()
