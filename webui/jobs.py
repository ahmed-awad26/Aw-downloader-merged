"""
AW Downloader Web UI — job manager.

Each download is a `Job` running yt-dlp / curl in a subprocess. Live progress
is parsed from yt-dlp's stdout (mirroring ytdl.sh:stream) and pushed to
subscribers (used by Server-Sent Events).
"""

from __future__ import annotations

import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import utils


# ─────────────────────────────────────────────────────────────
# Job state
# ─────────────────────────────────────────────────────────────


JOB_STATES = ("queued", "running", "paused", "stopping", "completed", "failed", "cancelled")


@dataclass
class Job:
    id: str
    url: str
    url_type: str
    target_name: str
    target_dir: str
    quality: str
    quality_label: str
    audio_only: bool
    fmt_string: str
    ext: str
    mode: str
    mode_label: str
    custom_playlist_url: Optional[str]
    state: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None

    # Progress
    progress: int = 0           # current item percent
    overall: int = 0            # entire playlist progress (0–100, derived)
    speed: str = ""
    eta: str = ""
    size: str = ""
    current_title: str = ""
    n_done: int = 0
    n_skip: int = 0
    n_total: int = 0
    last_message: str = ""
    error: str = ""

    log_path: str = ""
    pid: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "url_type": self.url_type,
            "target_name": self.target_name,
            "target_dir": self.target_dir,
            "quality": self.quality,
            "quality_label": self.quality_label,
            "audio_only": self.audio_only,
            "mode": self.mode,
            "mode_label": self.mode_label,
            "custom_playlist_url": self.custom_playlist_url,
            "state": self.state,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress,
            "overall": self.overall,
            "speed": self.speed,
            "eta": self.eta,
            "size": self.size,
            "current_title": self.current_title,
            "n_done": self.n_done,
            "n_skip": self.n_skip,
            "n_total": self.n_total,
            "last_message": self.last_message,
            "error": self.error,
            "log_path": self.log_path,
            "pid": self.pid,
        }


# ─────────────────────────────────────────────────────────────
# Manager
# ─────────────────────────────────────────────────────────────


class JobManager:
    def __init__(self) -> None:
        self._jobs: Dict[str, Job] = {}
        self._procs: Dict[str, subprocess.Popen] = {}
        self._subs: Dict[str, List[queue.Queue]] = {}
        self._global_subs: List[queue.Queue] = []
        self._lock = threading.RLock()

    # ── Subscription (SSE) ──────────────────────────────────────
    def subscribe(self, job_id: Optional[str] = None) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=1000)
        with self._lock:
            if job_id is None:
                self._global_subs.append(q)
            else:
                self._subs.setdefault(job_id, []).append(q)
        return q

    def unsubscribe(self, q: queue.Queue, job_id: Optional[str] = None) -> None:
        with self._lock:
            if job_id is None:
                if q in self._global_subs:
                    self._global_subs.remove(q)
            else:
                lst = self._subs.get(job_id) or []
                if q in lst:
                    lst.remove(q)

    def _publish(self, job: Job, kind: str = "update", extra: Optional[Dict[str, Any]] = None) -> None:
        payload = {"kind": kind, "job": job.to_dict()}
        if extra:
            payload.update(extra)
        with self._lock:
            consumers: List[queue.Queue] = list(self._global_subs) + list(self._subs.get(job.id, []))
        for q in consumers:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass  # slow consumer — drop

    # ── Public API ──────────────────────────────────────────────
    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [j.to_dict() for j in sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)]

    def get(self, job_id: str) -> Optional[Job]:
        return self._jobs.get(job_id)

    def get_dict(self, job_id: str) -> Optional[Dict[str, Any]]:
        j = self._jobs.get(job_id)
        return j.to_dict() if j else None

    def has_active(self) -> bool:
        with self._lock:
            return any(j.state in ("queued", "running", "paused", "stopping") for j in self._jobs.values())

    # ── Create + start ──────────────────────────────────────────
    def create(self, *, url: str, url_type: str, quality: str, mode: str,
               custom_playlist_url: Optional[str] = None,
               override_name: Optional[str] = None) -> Job:
        url = url.strip()
        if not url:
            raise ValueError("URL is required")

        # Normalize YouTube URLs to canonical channel/playlist/video
        canon_url = utils.normalize_yt_url(url) if url_type in ("channel", "playlist", "video") else url

        # Quality config
        q = utils.QUALITY_PRESETS.get(quality)
        if q is None:
            if url_type in utils.FILE_HOST_TYPES:
                quality = "best"
                q = {
                    "label": "Original file",
                    "format": "",
                    "audio_only": False,
                    "ext": "",
                }
            else:
                raise ValueError(f"Unknown quality preset: {quality}")

        if url_type in utils.FILE_HOST_TYPES:
            quality = "best"
            q = {"label": "Original file", "format": "", "audio_only": False, "ext": ""}

        # Mode validation (only meaningful for channels)
        if url_type == "channel":
            if mode not in utils.CHANNEL_MODES:
                raise ValueError(f"Unknown channel mode: {mode}")
            mode_label = utils.CHANNEL_MODES[mode]
            if mode == "custom_playlist" and not (custom_playlist_url or "").strip():
                raise ValueError("custom_playlist_url is required for custom_playlist mode")
        else:
            mode = "single"
            mode_label = ""
            custom_playlist_url = None

        target_name = override_name or utils.derive_target_name(canon_url, url_type)
        target_dir = utils.get_download_root() / utils.safe_name(target_name)
        target_dir.mkdir(parents=True, exist_ok=True)

        job = Job(
            id=uuid.uuid4().hex[:12],
            url=canon_url,
            url_type=url_type,
            target_name=target_name,
            target_dir=str(target_dir),
            quality=quality,
            quality_label=q["label"],
            audio_only=bool(q["audio_only"]),
            fmt_string=q["format"],
            ext=q["ext"],
            mode=mode,
            mode_label=mode_label,
            custom_playlist_url=custom_playlist_url,
        )
        log_path = target_dir / f"download_{time.strftime('%Y%m%d_%H%M%S')}.log"
        job.log_path = str(log_path)

        with self._lock:
            self._jobs[job.id] = job

        # Persist last-session state for "Resume last" feature
        utils.write_state({
            "INPUT_URL": job.url,
            "INPUT_NAME": job.target_name,
            "INPUT_SAFE": utils.safe_name(job.target_name),
            "INPUT_DIR": job.target_dir,
            "URL_TYPE": job.url_type,
            "DL_MODE": job.mode,
            "MODE_NAME": job.mode_label,
            "FORMAT": job.fmt_string,
            "QUALITY_NAME": job.quality_label,
            "AUDIO_ONLY": "true" if job.audio_only else "false",
            "EXT": job.ext,
            "CUSTOM_PL_URL": job.custom_playlist_url or "",
        })

        threading.Thread(target=self._run, args=(job.id,), daemon=True, name=f"job-{job.id}").start()
        return job

    # ── Pause / Resume / Stop ───────────────────────────────────
    def pause(self, job_id: str) -> bool:
        proc = self._procs.get(job_id)
        job = self._jobs.get(job_id)
        if not proc or not job or job.state != "running":
            return False
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGSTOP)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.send_signal(signal.SIGSTOP)
            except Exception:
                return False
        job.state = "paused"
        job.last_message = "Paused"
        self._publish(job)
        return True

    def resume(self, job_id: str) -> bool:
        proc = self._procs.get(job_id)
        job = self._jobs.get(job_id)
        if not proc or not job or job.state != "paused":
            return False
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGCONT)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.send_signal(signal.SIGCONT)
            except Exception:
                return False
        job.state = "running"
        job.last_message = "Resumed"
        self._publish(job)
        return True

    def stop(self, job_id: str) -> bool:
        proc = self._procs.get(job_id)
        job = self._jobs.get(job_id)
        if not job:
            return False
        if not proc or proc.poll() is not None:
            if job.state in ("running", "paused"):
                job.state = "cancelled"
                job.finished_at = time.time()
                self._publish(job)
            return True
        job.state = "stopping"
        self._publish(job)
        # Send SIGTERM to whole group then escalate
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        threading.Thread(target=self._stop_then_kill, args=(job_id, proc), daemon=True).start()
        return True

    def _stop_then_kill(self, job_id: str, proc: subprocess.Popen) -> None:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    # ── Resume last persisted session ───────────────────────────
    def resume_last(self) -> Optional[Job]:
        state = utils.read_state()
        if not state.get("INPUT_URL"):
            return None
        return self.create(
            url=state.get("INPUT_URL", ""),
            url_type=state.get("URL_TYPE") or utils.detect_url_type(state.get("INPUT_URL", "")),
            quality=_quality_from_state(state),
            mode=state.get("DL_MODE") or "single",
            custom_playlist_url=state.get("CUSTOM_PL_URL") or None,
            override_name=state.get("INPUT_NAME") or None,
        )

    # ── Internal: dispatch + run ────────────────────────────────
    def _run(self, job_id: str) -> None:
        job = self._jobs[job_id]
        job.state = "running"
        job.started_at = time.time()
        self._publish(job, kind="started")
        log = open(job.log_path, "a", encoding="utf-8", errors="replace")
        try:
            log.write(f"# AW Downloader job {job.id}\n# URL: {job.url}\n# Started: {time.ctime()}\n")
            log.flush()

            if job.url_type == "channel":
                self._run_channel(job, log)
            elif job.url_type in ("playlist", "video", "other"):
                self._run_simple_yt(job, log)
            elif job.url_type == "mega":
                self._run_mega(job, log)
            elif job.url_type in ("mediafire", "fourshared", "fileshare"):
                self._run_via_ytdlp(job, log, job.url, Path(job.target_dir))
            elif job.url_type in ("gdrive", "dropbox", "onedrive", "directfile"):
                self._run_filehost(job, log)
            else:
                self._run_simple_yt(job, log)

            if job.state not in ("failed", "cancelled", "stopping"):
                if job.error and job.n_done == 0 and job.n_skip == 0:
                    job.state = "failed"
                    job.last_message = f"Failed — {job.error[:120]}"
                else:
                    job.state = "completed"
                    job.progress = 100
                    job.overall = 100
                    job.last_message = (
                        f"Done — {job.n_done} downloaded, {job.n_skip} skipped"
                    )
        except Exception as exc:  # pragma: no cover
            job.state = "failed"
            job.error = str(exc)
            log.write(f"ERROR: {exc}\n")
        finally:
            job.finished_at = time.time()
            try:
                log.write(f"# Finished: {time.ctime()}  state={job.state}\n")
            except Exception:
                pass
            log.close()
            self._procs.pop(job_id, None)
            self._publish(job, kind="finished")

    # ── Helpers used by all sub-runners ─────────────────────────
    def _spawn(self, job: Job, args: List[str], cwd: Optional[Path] = None,
               env_extra: Optional[Dict[str, str]] = None) -> int:
        """Run a subprocess and stream its output through the yt-dlp parser."""
        env = os.environ.copy()
        if env_extra:
            env.update(env_extra)
        proc = subprocess.Popen(
            args,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            preexec_fn=os.setsid if os.name != "nt" else None,
        )
        self._procs[job.id] = proc
        job.pid = proc.pid
        self._publish(job)
        try:
            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, ""):
                if not raw:
                    break
                line = raw.rstrip("\n")
                self._parse_ytdlp_line(job, line)
        except Exception as exc:  # pragma: no cover
            job.error = str(exc)
        rc = proc.wait()
        return rc

    def _run_simple_yt(self, job: Job, log) -> None:
        out_dir = Path(job.target_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        rc = self._yt_dlp(job, log, job.url, out_dir)
        if rc != 0 and job.state not in ("cancelled", "stopping"):
            if not job.error:
                job.error = f"yt-dlp exited with code {rc}"
            if job.n_done == 0 and job.n_skip == 0:
                job.state = "failed"

    def _run_channel(self, job: Job, log) -> None:
        base = Path(job.target_dir)
        if job.mode in ("uploads",):
            out = base / "Uploads"
            out.mkdir(parents=True, exist_ok=True)
            self._yt_dlp(job, log, f"{job.url}/videos", out)
        elif job.mode == "playlists":
            self._dl_playlists(job, log)
        elif job.mode == "all":
            self._dl_playlists(job, log)
            out = base / "Uploads"
            out.mkdir(parents=True, exist_ok=True)
            self._yt_dlp(job, log, f"{job.url}/videos", out)
        elif job.mode == "all_uncategorized":
            self._dl_playlists(job, log)
            out = base / "Uploads"
            out.mkdir(parents=True, exist_ok=True)
            self._yt_dlp(job, log, f"{job.url}/videos", out)
            uc = base / "Uncategorized"
            uc.mkdir(parents=True, exist_ok=True)
            # Build skip-archive of all playlist video IDs
            skip_arc = base / ".playlist_skip_archive"
            self._build_playlist_skip_archive(job.url, skip_arc, log)
            self._yt_dlp(job, log, f"{job.url}/videos", uc, extra_args=["--download-archive", str(skip_arc)])
        elif job.mode == "latest":
            out = base / "Latest"
            out.mkdir(parents=True, exist_ok=True)
            datefile = base / ".last_run"
            extra: List[str] = []
            if datefile.exists():
                date_after = datefile.read_text(encoding="utf-8", errors="replace").strip()
                if date_after:
                    extra = ["--dateafter", date_after]
                    job.last_message = f"Filtering from {date_after}"
            self._yt_dlp(job, log, f"{job.url}/videos", out, extra_args=extra)
            datefile.write_text(time.strftime("%Y%m%d"), encoding="utf-8")
        elif job.mode == "custom_playlist":
            pl_url = job.custom_playlist_url or ""
            m = re.search(r"list=([^&]+)", pl_url)
            slug = (m.group(1)[:20] if m else "Custom")
            out = base / "Playlists" / slug
            out.mkdir(parents=True, exist_ok=True)
            self._yt_dlp(job, log, pl_url, out)
        else:
            self._yt_dlp(job, log, job.url, base)

    def _build_playlist_skip_archive(self, channel_url: str, dest: Path, log) -> None:
        """Build an archive listing all videos that appear in any playlist —
        used by 'All + Uncategorized' mode."""
        try:
            result = subprocess.run(
                [
                    "yt-dlp",
                    "--flat-playlist",
                    "--no-warnings",
                    "--print", "%(id)s",
                    f"{channel_url}/playlists",
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
            ids = [
                ln.strip()
                for ln in (result.stdout or "").splitlines()
                if ln.strip()
            ]
            with dest.open("w", encoding="utf-8") as f:
                for vid in ids:
                    f.write(f"youtube {vid}\n")
            log.write(f"# Skip-archive: {len(ids)} ids\n")
        except Exception as exc:
            log.write(f"WARN: skip-archive build failed: {exc}\n")

    def _dl_playlists(self, job: Job, log) -> None:
        base = Path(job.target_dir)
        try:
            result = subprocess.run(
                [
                    "yt-dlp",
                    "--flat-playlist",
                    "--no-warnings",
                    "--print", "%(id)s|||%(title)s",
                    f"{job.url}/playlists",
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
        except Exception as exc:
            job.error = f"playlist enumeration failed: {exc}"
            return
        playlists: List[Dict[str, str]] = []
        seen = set()
        for line in (result.stdout or "").splitlines():
            if "|||" not in line:
                continue
            pl_id, title = line.split("|||", 1)
            pl_id = pl_id.strip()
            if not pl_id.startswith("PL") or pl_id in seen:
                continue
            seen.add(pl_id)
            playlists.append({"id": pl_id, "title": title.strip() or pl_id})
        if not playlists:
            log.write("# No named playlists found\n")
            return
        global_arc = base / ".global_playlist_archive"
        global_arc.touch(exist_ok=True)
        for i, pl in enumerate(playlists, 1):
            if job.state in ("cancelled", "stopping"):
                break
            safe = re.sub(r'[\\/*?:"<>|]', "_", pl["title"])[:80] or f"Playlist_{i}"
            out = base / "Playlists" / safe
            out.mkdir(parents=True, exist_ok=True)
            job.last_message = f"Playlist {i}/{len(playlists)} — {pl['title'][:50]}"
            self._publish(job)
            self._yt_dlp(
                job, log,
                f"https://www.youtube.com/playlist?list={pl['id']}",
                out,
                archive_override=global_arc,
            )

    # ── yt-dlp invocation (mirrors run_ytdlp in ytdl.sh) ───────
    def _yt_dlp(self, job: Job, log, url: str, out_dir: Path,
                archive_override: Optional[Path] = None,
                extra_args: Optional[List[str]] = None) -> int:
        if not shutil.which("yt-dlp"):
            job.error = "yt-dlp is not installed"
            job.state = "failed"
            return 1
        out_dir.mkdir(parents=True, exist_ok=True)
        if job.audio_only:
            tmpl = str(out_dir / "%(title)s.%(ext)s")
        else:
            tmpl = str(out_dir / "%(title)s [%(id)s].%(ext)s")

        archive = archive_override or (out_dir / ".ytdl_archive")
        args: List[str] = [
            "yt-dlp",
            "--ignore-errors", "--no-abort-on-error", "--continue",
            "--download-archive", str(archive),
            "--retries", "10", "--fragment-retries", "20", "--retry-sleep", "5",
            "--concurrent-fragments", "4",
            "--add-metadata", "--newline",
            "--no-warnings",
            "-o", tmpl,
        ]
        if job.audio_only:
            args += ["-x", "--audio-format", job.ext, "--audio-quality", "0"]
        else:
            args += ["--merge-output-format", "mp4"]
            if job.fmt_string:
                args += ["-f", job.fmt_string]
        if extra_args:
            args += list(extra_args)
        args.append(url)

        log.write(f"\n$ {' '.join(shlex.quote(a) for a in args)}\n")
        log.flush()
        return self._spawn(job, args, cwd=out_dir)

    def _run_mega(self, job: Job, log) -> None:
        out_dir = Path(job.target_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        if shutil.which("megadl"):
            args = ["megadl", "--path", str(out_dir), job.url]
        elif shutil.which("mega-get"):
            args = ["mega-get", f"--path={out_dir}", job.url]
        else:
            job.error = "megatools not installed (pkg install megatools)"
            job.state = "failed"
            return
        log.write(f"\n$ {' '.join(shlex.quote(a) for a in args)}\n")
        log.flush()
        self._spawn(job, args, cwd=out_dir)

    def _run_via_ytdlp(self, job: Job, log, url: str, out_dir: Path) -> None:
        """yt-dlp native engine for hosts it supports natively (MediaFire, 4Shared…)."""
        if not shutil.which("yt-dlp"):
            job.error = "yt-dlp is not installed"
            job.state = "failed"
            return
        out_dir.mkdir(parents=True, exist_ok=True)
        tmpl = str(out_dir / "%(title)s.%(ext)s")
        args = [
            "yt-dlp",
            "--no-warnings", "--ignore-errors",
            "--retries", "5", "--fragment-retries", "10",
            "--newline",
            "-o", tmpl,
            url,
        ]
        log.write(f"\n$ {' '.join(shlex.quote(a) for a in args)}\n")
        log.flush()
        self._spawn(job, args, cwd=out_dir)

    def _run_filehost(self, job: Job, log) -> None:
        """Direct downloader for GDrive / Dropbox / OneDrive / direct file URLs."""
        out_dir = Path(job.target_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        url = job.url
        if job.url_type == "gdrive":
            url = utils.gdrive_direct(url)
        elif job.url_type == "dropbox":
            url = utils.dropbox_direct(url)
        elif job.url_type == "onedrive":
            url = utils.onedrive_direct(url)
        url = utils.extract_redirect_target(url)
        if utils.is_ad_redirect(url):
            job.state = "failed"
            job.error = "URL looks like an ad/tracker redirect"
            return

        # Resolve via yt-dlp -g if possible
        try:
            resolved = subprocess.check_output(
                ["yt-dlp", "-g", "--no-warnings", "--no-playlist", url],
                text=True, stderr=subprocess.DEVNULL, timeout=45,
            ).strip().splitlines()
            if resolved and resolved[-1].startswith("http"):
                url = resolved[-1]
        except Exception:
            pass

        # Probe filename + size
        probe = utils.probe_file(url)
        fname = probe.get("filename") or _filename_from_url(url) or f"download_{int(time.time())}"
        out_path = out_dir / re.sub(r'[\\/*?:"<>|]', "_", fname)
        if out_path.exists():
            job.last_message = f"Already exists: {out_path.name}"
            job.n_skip = 1
            return

        if not shutil.which("curl"):
            job.error = "curl is not installed"
            job.state = "failed"
            return
        tmp_file = out_dir / f".aw_tmp_{job.id}"
        args = [
            "curl", "-L", "--max-time", "3600",
            "-H", "User-Agent: Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36",
            "-H", "Accept: */*",
            "--retry", "5", "--retry-delay", "5",
            "-C", "-",
            "--progress-bar",
            "-o", str(tmp_file),
            url,
        ]
        log.write(f"\n$ {' '.join(shlex.quote(a) for a in args)}\n")
        log.flush()
        rc = self._spawn(job, args, cwd=out_dir)
        if rc == 0 and tmp_file.exists() and tmp_file.stat().st_size > 0:
            try:
                tmp_file.rename(out_path)
                size = out_path.stat().st_size
                job.size = utils.fmt_size(size) or ""
                job.current_title = out_path.name
                job.n_done = 1
                job.last_message = f"Saved → {out_path.name}  ({utils.fmt_size(size)})"
            except Exception as exc:  # pragma: no cover
                job.error = str(exc)
        else:
            try:
                if tmp_file.exists():
                    tmp_file.unlink()
            except Exception:
                pass
            if not job.error:
                job.error = f"curl exit {rc}"
            job.state = "failed"

    # ── yt-dlp output parser (mirrors stream() in ytdl.sh) ─────
    _RE_DEST = re.compile(r"^\[download\] Destination:\s*(.+)$")
    _RE_SKIP = re.compile(r"^\[download\]\s+(.+)\s+has already been downloaded")
    _RE_PROG = re.compile(
        r"^\[download\]\s+([0-9]+\.[0-9]+)%(?:\s+of\s+~?([0-9.]+\w+))?"
        r"(?:\s+at\s+([0-9.]+\w+/s|\w+/s))?(?:\s+ETA\s+([0-9:]+))?"
    )
    _RE_DONE = re.compile(r"^\[download\] 100(?:\.0)?% of .* in [0-9]")
    _RE_PL_PROG = re.compile(r"^\[download\] Downloading item (\d+) of (\d+)")
    _RE_CURL = re.compile(r"([0-9]+\.?[0-9]*)%")

    def _parse_ytdlp_line(self, job: Job, line: str) -> None:
        with open(job.log_path, "a", encoding="utf-8", errors="replace") as log:
            log.write(line + "\n")

        m = self._RE_DEST.match(line)
        if m:
            path = m.group(1).strip()
            title = Path(path).stem
            title = re.sub(r"\s\[.*\]$", "", title)
            title = re.sub(r"\.f\d+\.\w+$", "", title)
            job.current_title = title[:120]
            job.progress = 0
            job.last_message = f"▸ {job.current_title}"
            self._publish(job)
            return

        m = self._RE_SKIP.match(line)
        if m:
            job.n_skip += 1
            job.last_message = f"↷  {m.group(1)[:80]}"
            self._publish(job)
            return

        m = self._RE_PL_PROG.match(line)
        if m:
            i, n = int(m.group(1)), int(m.group(2))
            job.n_total = n
            if n:
                job.overall = max(job.overall, int(i / n * 100))
            job.last_message = f"Item {i}/{n}"
            self._publish(job)
            return

        m = self._RE_PROG.match(line)
        if m:
            try:
                job.progress = int(float(m.group(1)))
            except ValueError:
                pass
            if m.group(2):
                job.size = m.group(2)
            if m.group(3):
                job.speed = m.group(3)
            if m.group(4):
                job.eta = m.group(4)
            self._publish(job)
            return

        if self._RE_DONE.match(line):
            job.progress = 100
            job.n_done += 1
            job.last_message = f"✔ {job.current_title}  [dl:{job.n_done} skip:{job.n_skip}]"
            self._publish(job)
            return

        if line.startswith("[ffmpeg]") or line.startswith("[Merger]"):
            job.last_message = "⚙ Merging…"
            self._publish(job)
            return

        if line.startswith("ERROR"):
            job.error = line[:500]
            job.last_message = line[:200]
            self._publish(job)
            return

        # curl-style "33.3%" lines from file-host downloader
        cm = self._RE_CURL.search(line)
        if cm and (line.lstrip().startswith("##") or "%" in line):
            try:
                job.progress = max(job.progress, int(float(cm.group(1))))
                self._publish(job)
            except ValueError:
                pass


def _filename_from_url(url: str) -> Optional[str]:
    try:
        from urllib.parse import urlparse
        p = urlparse(url)
        name = Path(p.path).name
        return name or None
    except Exception:
        return None


def _quality_from_state(state: Dict[str, str]) -> str:
    if state.get("AUDIO_ONLY") == "true":
        return "mp3" if (state.get("EXT") or "mp3").lower() == "mp3" else "m4a"
    fmt = state.get("FORMAT") or ""
    for key in ("2160", "1080", "720", "480", "360"):
        if key in fmt:
            return f"{key}p"
    return "best"
