"""
AW Downloader Web UI — utilities.

URL detection, normalization, file probing, system info.
Mirrors the logic of ytdl.sh / ytdl_helper.py so the Web UI exposes
the same behaviour as the TUI.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse


# ─────────────────────────────────────────────────────────────
# Filesystem layout
# ─────────────────────────────────────────────────────────────

WEBUI_DIR = Path(__file__).resolve().parent
SCRIPT_DIR = WEBUI_DIR.parent
HELPER_PATH = SCRIPT_DIR / "ytdl_helper.py"
BOOTSTRAP_PATH = SCRIPT_DIR / "bin" / "aw-bootstrap.sh"
CONFIG_PATH = SCRIPT_DIR / ".config"
STATE_PATH = Path.home() / ".ytdl_state"


def _candidate_storage_roots() -> List[Path]:
    return [
        Path.home() / "storage" / "shared",
        Path("/sdcard"),
        Path("/storage/emulated/0"),
    ]


def default_download_root() -> Path:
    """Pick the first writable storage location, mirroring ytdl.sh."""
    for cand in _candidate_storage_roots():
        try:
            if cand.is_dir() and os.access(cand, os.W_OK):
                return cand / "Download" / "AW-DL"
        except OSError:
            continue
    return Path.home() / "downloads" / "AW-DL"


def read_config() -> Dict[str, str]:
    """Parse the project's .config file (KEY=VALUE format)."""
    cfg: Dict[str, str] = {}
    if CONFIG_PATH.exists():
        for raw in CONFIG_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            val = val.strip().strip('"').strip("'")
            cfg[key.strip()] = val
    return cfg


def write_config(updates: Dict[str, str]) -> Dict[str, str]:
    cfg = read_config()
    cfg.update(updates)
    lines = [f'{k}="{v}"' for k, v in cfg.items()]
    CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cfg


def get_download_root() -> Path:
    cfg = read_config()
    val = cfg.get("DOWNLOAD_ROOT")
    if val:
        return Path(os.path.expanduser(val))
    return default_download_root()


def set_download_root(path: str) -> Path:
    p = Path(os.path.expanduser(path)).resolve()
    p.mkdir(parents=True, exist_ok=True)
    if not os.access(p, os.W_OK):
        raise PermissionError(f"Cannot write to {p}")
    write_config({"DOWNLOAD_ROOT": str(p)})
    return p


# ─────────────────────────────────────────────────────────────
# URL detection & normalization (mirrors ytdl.sh:detect_url_type)
# ─────────────────────────────────────────────────────────────

_AD_PATTERNS = re.compile(
    r"ads\.|adclick\.|doubleclick\.|googlesyndication\.|adnxs\.com|adform\.net|"
    r"outbrain\.|taboola\.|propellerads\.|adf\.ly|linkvertise\.|ouo\.io|sh\.st|"
    r"bc\.vc|sub2unlock\.|shorte\.st|shrinkme\.",
    re.IGNORECASE,
)

URL_TYPES = (
    "channel",
    "playlist",
    "video",
    "gdrive",
    "dropbox",
    "mega",
    "mediafire",
    "fourshared",
    "onedrive",
    "fileshare",
    "directfile",
    "other",
)

URL_TYPE_LABELS = {
    "channel": "YouTube Channel",
    "playlist": "YouTube Playlist",
    "video": "YouTube Video / Short",
    "gdrive": "Google Drive",
    "dropbox": "Dropbox",
    "mega": "Mega.nz",
    "mediafire": "MediaFire",
    "fourshared": "4Shared",
    "onedrive": "OneDrive",
    "fileshare": "File-host (GoFile / PixelDrain / WeTransfer …)",
    "directfile": "Direct file (.zip .pdf .apk …)",
    "other": "Generic video / unknown",
}

FILE_HOST_TYPES = {
    "gdrive",
    "dropbox",
    "mega",
    "mediafire",
    "fourshared",
    "onedrive",
    "fileshare",
    "directfile",
}


def detect_url_type(url: str) -> str:
    u = url.strip()
    if re.search(r"youtube\.com/(@[^/?]+|channel/|c/|user/)", u):
        return "channel"
    if re.search(r"youtube\.com/playlist\?list=|list=PL[A-Za-z0-9_-]+", u):
        return "playlist"
    if re.search(r"youtube\.com/watch\?|youtube\.com/shorts/|youtu\.be/", u):
        return "video"
    if re.search(r"drive\.google\.com|docs\.google\.com.*export", u):
        return "gdrive"
    if re.search(r"dropbox\.com/(s|sh|scl)/", u):
        return "dropbox"
    if re.search(r"mega\.nz|mega\.co\.nz", u):
        return "mega"
    if re.search(r"mediafire\.com/(file|download)/", u):
        return "mediafire"
    if re.search(r"4shared\.com/(file|download|zip)/", u):
        return "fourshared"
    if re.search(r"1drv\.ms|onedrive\.live\.com", u):
        return "onedrive"
    if re.search(
        r"gofile\.io|pixeldrain\.com|sendspace\.com|wetransfer\.com|filetransfer\.io",
        u,
    ):
        return "fileshare"
    if re.search(
        r"\.(zip|rar|7z|gz|bz2|pdf|mp3|wav|flac|aac|ogg|apk|exe|dmg|iso|docx?|"
        r"xlsx?|pptx?|epub|mobi)([?#]|$)",
        u,
        re.IGNORECASE,
    ):
        return "directfile"
    return "other"


def normalize_yt_url(url: str) -> str:
    u = url.strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    u = re.sub(r"^https://youtube\.com", "https://www.youtube.com", u)
    u = re.sub(r"^https://m\.youtube\.com", "https://www.youtube.com", u)
    u = re.sub(r"^https://music\.youtube\.com", "https://www.youtube.com", u)
    if re.search(r"/@[^/?]|/channel/|/c/|/user/", u):
        u = re.sub(r"\?.*$", "", u).rstrip("/")
        m = re.search(r"/@[^/]+", u)
        if m:
            return "https://www.youtube.com" + m.group(0)
        m = re.search(r"/channel/UC[A-Za-z0-9_-]+", u)
        if m:
            return "https://www.youtube.com" + m.group(0)
        m = re.search(r"/c/[^/]+", u)
        if m:
            return "https://www.youtube.com" + m.group(0)
        m = re.search(r"/user/[^/]+", u)
        if m:
            return "https://www.youtube.com" + m.group(0)
    return u


def derive_target_name(url: str, url_type: str) -> str:
    """Derive a folder-friendly name for the target — same idea as
    ytdl.sh:get_url_input."""
    if url_type == "channel":
        if "/@" in url:
            m = re.search(r"@([^/?]+)", url)
            if m:
                return m.group(1)
        if "/channel/" in url:
            m = re.search(r"UC[A-Za-z0-9_-]+", url)
            if m:
                return m.group(0)
        return url.rstrip("/").rsplit("/", 1)[-1] or "Channel"
    if url_type == "playlist":
        m = re.search(r"list=([^&]+)", url)
        return f"Playlist_{(m.group(1) if m else 'unknown')[:16]}"
    if url_type == "video":
        m = re.search(r"[?&]v=([^&]+)", url)
        if m:
            return f"Video_{m.group(1)[:12]}"
        m = re.search(r"youtu\.be/([^?&/]+)", url)
        if m:
            return f"Video_{m.group(1)[:12]}"
        m = re.search(r"shorts/([^?&/]+)", url)
        if m:
            return f"Video_{m.group(1)[:12]}"
        return f"Video_{int(time.time())}"
    host = re.match(r"https?://([^/]+)", url)
    if host:
        return re.sub(r"^www\.", "", host.group(1))[:32] or f"Download_{int(time.time())}"
    return f"Download_{int(time.time())}"


def safe_name(name: str, max_len: int = 60) -> str:
    """ASCII-friendly directory slug, like ytdl.sh's INPUT_SAFE."""
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", name or "")[:max_len]
    return safe or f"Download_{int(time.time())}"


def is_ad_redirect(url: str) -> bool:
    return bool(_AD_PATTERNS.search(url or ""))


def extract_redirect_target(url: str) -> str:
    try:
        q = parse_qs(urlparse(url).query)
        for key in ("url", "u", "target", "dest", "destination", "redirect", "redirect_url", "r"):
            if key in q and q[key]:
                cand = unquote(q[key][0]).strip()
                if cand.startswith(("http://", "https://")):
                    return cand
    except Exception:
        pass
    return url


# ─────────────────────────────────────────────────────────────
# yt-dlp / ffmpeg presence + system info
# ─────────────────────────────────────────────────────────────


def tool_version(name: str, args: Optional[List[str]] = None) -> Optional[str]:
    if not shutil.which(name):
        return None
    cmd = [name] + (args or ["--version"])
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=8)
        return out.strip().splitlines()[0] if out.strip() else None
    except Exception:
        return None


def system_info() -> Dict[str, Any]:
    root = get_download_root()
    used_bytes = 0
    if root.exists():
        try:
            for p in root.rglob("*"):
                if p.is_file():
                    used_bytes += p.stat().st_size
        except Exception:
            pass

    last_runs: List[Dict[str, str]] = []
    if root.exists():
        for f in root.glob("*/.last_run"):
            try:
                last_runs.append({
                    "channel": f.parent.name,
                    "date": f.read_text(encoding="utf-8", errors="replace").strip(),
                })
            except Exception:
                continue
        last_runs.sort(key=lambda r: r["date"], reverse=True)

    disk_total = disk_free = None
    try:
        st = shutil.disk_usage(root.parent if not root.exists() else root)
        disk_total = st.total
        disk_free = st.free
    except Exception:
        pass

    return {
        "tools": {
            "yt-dlp": tool_version("yt-dlp"),
            "ffmpeg": (tool_version("ffmpeg", ["-version"]) or "").split()[2]
            if tool_version("ffmpeg", ["-version"]) else None,
            "python": sys.version.split()[0],
            "curl": tool_version("curl"),
            "git": tool_version("git"),
            "megatools": tool_version("megadl") or tool_version("mega-get"),
        },
        "download_root": str(root),
        "download_root_writable": os.access(root.parent, os.W_OK)
        if not root.exists()
        else os.access(root, os.W_OK),
        "used_bytes": used_bytes,
        "used_human": fmt_size(used_bytes),
        "disk_total": disk_total,
        "disk_free": disk_free,
        "disk_total_human": fmt_size(disk_total) if disk_total else None,
        "disk_free_human": fmt_size(disk_free) if disk_free else None,
        "last_runs": last_runs,
        "platform": sys.platform,
        "version": "3.1.0",
    }


def fmt_size(num: Optional[int]) -> Optional[str]:
    if num is None:
        return None
    try:
        n = float(num)
    except Exception:
        return None
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while n >= 1024 and idx < len(units) - 1:
        n /= 1024.0
        idx += 1
    return f"{n:.1f} {units[idx]}" if idx else f"{int(n)} B"


# ─────────────────────────────────────────────────────────────
# File probing  (delegates to ytdl_helper.py probe_file_url)
# ─────────────────────────────────────────────────────────────


def probe_file(url: str) -> Dict[str, Any]:
    """Probe a file-host URL for filename + size + content-type."""
    try:
        result = subprocess.run(
            [sys.executable, str(HELPER_PATH), "probe-file", url],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return json.loads(result.stdout)
    except Exception as exc:  # pragma: no cover — defensive
        return {"ok": False, "error": str(exc), "url": url}
    return {"ok": False, "url": url, "error": "probe failed"}


# ─────────────────────────────────────────────────────────────
# yt-dlp metadata for video / playlist / channel
# ─────────────────────────────────────────────────────────────


def yt_metadata(url: str, timeout: int = 60) -> Dict[str, Any]:
    """Fetch lightweight metadata via yt-dlp --dump-single-json."""
    if not shutil.which("yt-dlp"):
        return {"ok": False, "error": "yt-dlp not installed"}
    try:
        result = subprocess.run(
            [
                "yt-dlp",
                "--dump-single-json",
                "--no-warnings",
                "--flat-playlist",
                "--skip-download",
                "--playlist-items", "1-5",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return {"ok": False, "error": (result.stderr or "no metadata").strip()[:500]}
        meta = json.loads(result.stdout)
        return {
            "ok": True,
            "title": meta.get("title") or meta.get("uploader") or meta.get("channel"),
            "channel": meta.get("channel") or meta.get("uploader"),
            "uploader_url": meta.get("uploader_url") or meta.get("channel_url"),
            "extractor": meta.get("extractor_key") or meta.get("extractor"),
            "playlist_count": meta.get("playlist_count"),
            "n_entries": meta.get("n_entries"),
            "duration": meta.get("duration"),
            "duration_string": meta.get("duration_string"),
            "thumbnail": meta.get("thumbnail"),
            "view_count": meta.get("view_count"),
            "upload_date": meta.get("upload_date"),
            "webpage_url": meta.get("webpage_url"),
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "yt-dlp metadata fetch timed out"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def yt_playlists_for_channel(url: str, timeout: int = 60) -> List[Dict[str, str]]:
    """List named playlists for a channel — used by 'Custom playlist' picker."""
    if not shutil.which("yt-dlp"):
        return []
    pl_url = url.rstrip("/") + "/playlists"
    try:
        result = subprocess.run(
            [
                "yt-dlp",
                "--flat-playlist",
                "--no-warnings",
                "--print", "%(id)s|||%(title)s",
                pl_url,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception:
        return []
    out = []
    seen = set()
    for line in (result.stdout or "").splitlines():
        if "|||" not in line:
            continue
        pl_id, title = line.split("|||", 1)
        pl_id = pl_id.strip()
        if not pl_id.startswith("PL") or pl_id in seen:
            continue
        seen.add(pl_id)
        out.append({
            "id": pl_id,
            "title": title.strip() or pl_id,
            "url": f"https://www.youtube.com/playlist?list={pl_id}",
        })
    return out


# ─────────────────────────────────────────────────────────────
# Formats & modes (mirrors select_quality / select_mode)
# ─────────────────────────────────────────────────────────────

QUALITY_PRESETS: Dict[str, Dict[str, Any]] = {
    "best":  {"label": "Best (auto)",    "format": "bestvideo+bestaudio/best",                              "audio_only": False, "ext": "mp4"},
    "2160p": {"label": "4K 2160p",       "format": "bestvideo[height<=2160]+bestaudio/best[height<=2160]", "audio_only": False, "ext": "mp4"},
    "1080p": {"label": "1080p HD",       "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]", "audio_only": False, "ext": "mp4"},
    "720p":  {"label": "720p HD",        "format": "bestvideo[height<=720]+bestaudio/best[height<=720]",   "audio_only": False, "ext": "mp4"},
    "480p":  {"label": "480p SD",        "format": "bestvideo[height<=480]+bestaudio/best[height<=480]",   "audio_only": False, "ext": "mp4"},
    "360p":  {"label": "360p LQ",        "format": "bestvideo[height<=360]+bestaudio/best[height<=360]",   "audio_only": False, "ext": "mp4"},
    "mp3":   {"label": "MP3 audio only", "format": "bestaudio/best",                                       "audio_only": True,  "ext": "mp3"},
    "m4a":   {"label": "M4A audio only", "format": "bestaudio/best",                                       "audio_only": True,  "ext": "m4a"},
}

CHANNEL_MODES: Dict[str, str] = {
    "playlists":         "Playlists only",
    "uploads":           "Uploads only",
    "all":               "Playlists + Uploads (dedup)",
    "all_uncategorized": "All + Uncategorized (not in any playlist)",
    "latest":            "Latest since last run",
    "custom_playlist":   "Custom Playlist URL",
}


# ─────────────────────────────────────────────────────────────
# Folder / archive utilities
# ─────────────────────────────────────────────────────────────


def list_folders(root: Optional[Path] = None) -> List[Dict[str, Any]]:
    root = root or get_download_root()
    out: List[Dict[str, Any]] = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        size = 0
        n_files = 0
        try:
            for p in d.rglob("*"):
                if p.is_file():
                    size += p.stat().st_size
                    n_files += 1
        except Exception:
            pass
        last_run = None
        lr = d / ".last_run"
        if lr.exists():
            try:
                last_run = lr.read_text(encoding="utf-8", errors="replace").strip()
            except Exception:
                last_run = None
        out.append({
            "name": d.name,
            "path": str(d),
            "size": size,
            "size_human": fmt_size(size),
            "files": n_files,
            "last_run": last_run,
        })
    return out


def list_files_in_folder(folder: Path, max_files: int = 5000) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not folder.exists() or not folder.is_dir():
        return out
    base = folder.resolve()
    for p in sorted(base.rglob("*")):
        if p.is_file():
            try:
                rel = p.relative_to(base)
            except ValueError:
                continue
            if rel.parts and rel.parts[0].startswith("."):
                # Skip hidden/system files (.ytdl_archive, logs etc) for the
                # default file listing — but logs are shown via a separate API.
                continue
            try:
                stat = p.stat()
            except OSError:
                continue
            out.append({
                "rel": str(rel),
                "name": p.name,
                "size": stat.st_size,
                "size_human": fmt_size(stat.st_size),
                "mtime": int(stat.st_mtime),
            })
            if len(out) >= max_files:
                break
    return out


# ─────────────────────────────────────────────────────────────
# Last-session state (mirrors $HOME/.ytdl_state used by ytdl.sh)
# ─────────────────────────────────────────────────────────────


def read_state() -> Dict[str, str]:
    """Read the last persisted session — written by both the bash TUI and us."""
    state: Dict[str, str] = {}
    if not STATE_PATH.exists():
        return state
    for raw in STATE_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if "=" not in line or line.startswith("#"):
            continue
        k, _, v = line.partition("=")
        state[k.strip()] = v.strip().strip('"').strip("'")
    return state


def write_state(state: Dict[str, str]) -> None:
    lines = [f'{k}="{v}"' for k, v in state.items() if v is not None]
    STATE_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def clear_state() -> None:
    if STATE_PATH.exists():
        STATE_PATH.unlink()


# ─────────────────────────────────────────────────────────────
# Direct-URL resolution helpers (mirrors _gdrive_direct etc.)
# ─────────────────────────────────────────────────────────────


def gdrive_direct(url: str) -> str:
    m = re.search(r"/file/d/([^/?]+)", url)
    if not m:
        m = re.search(r"[?&]id=([A-Za-z0-9_-]+)", url)
    if m:
        fid = m.group(1)
        return (
            f"https://drive.usercontent.google.com/download?id={fid}"
            "&export=download&authuser=0&confirm=t"
        )
    return url


def dropbox_direct(url: str) -> str:
    if re.search(r"[?&]dl=", url):
        return url.replace("dl=0", "dl=1")
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}dl=1"


def onedrive_direct(url: str) -> str:
    if re.search(r"download=", url):
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}download=1"


# ─────────────────────────────────────────────────────────────
# Small dataclasses
# ─────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────
# Doctor / Repair — wrapper around bin/aw-bootstrap.sh
# ─────────────────────────────────────────────────────────────


REQUIRED_TOOLS = ["python3", "pip", "yt-dlp", "ffmpeg", "curl", "git", "jq", "unzip", "flask", "megatools"]


def _tool_works(name: str) -> bool:
    """Functional probe for a tool — same checks aw-bootstrap.sh uses."""
    try:
        if name == "python3":
            return subprocess.run([sys.executable, "--version"], capture_output=True, timeout=5).returncode == 0
        if name == "pip":
            return subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True, timeout=5).returncode == 0
        if name == "flask":
            return subprocess.run([sys.executable, "-c", "import flask"], capture_output=True, timeout=5).returncode == 0
        if name == "requests":
            return subprocess.run([sys.executable, "-c", "import requests"], capture_output=True, timeout=5).returncode == 0
        if name == "megatools":
            return shutil.which("megadl") is not None or shutil.which("mega-get") is not None
        if not shutil.which(name):
            return False
        if name == "ffmpeg":
            return subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=5).returncode == 0
        if name == "yt-dlp":
            return subprocess.run(["yt-dlp", "--version"], capture_output=True, timeout=8).returncode == 0
        if name == "unzip":
            # unzip has weird exit codes on --version; -h is the canonical probe
            return subprocess.run(["unzip", "-h"], capture_output=True, timeout=5).returncode == 0
        if name == "jq":
            return subprocess.run(["jq", "--version"], capture_output=True, timeout=5).returncode == 0
        return subprocess.run([name, "--version"], capture_output=True, timeout=5).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def doctor() -> Dict[str, Any]:
    """Report status of every required tool."""
    items = []
    missing = []
    for t in REQUIRED_TOOLS:
        ok = _tool_works(t)
        ver = None
        if ok and t not in ("flask", "requests", "pip", "megatools"):
            ver = tool_version(t) if t != "ffmpeg" else (
                tool_version("ffmpeg", ["-version"]) or ""
            ).split()[2] if tool_version("ffmpeg", ["-version"]) else None
        elif ok and t == "pip":
            try:
                r = subprocess.run([sys.executable, "-m", "pip", "--version"],
                                   capture_output=True, text=True, timeout=5)
                ver = (r.stdout or "").strip().split()[1] if r.returncode == 0 else None
            except Exception:
                pass
        elif ok and t in ("flask", "requests"):
            try:
                r = subprocess.run([sys.executable, "-c", f"import {t}; print({t}.__version__)"],
                                   capture_output=True, text=True, timeout=5)
                ver = (r.stdout or "").strip()
            except Exception:
                pass
        items.append({"tool": t, "ok": ok, "version": ver,
                      "optional": t in ("megatools", "requests")})
        if not ok and t not in ("megatools",):
            missing.append(t)
    return {
        "ok": len(missing) == 0,
        "items": items,
        "missing": missing,
        "platform": _detect_platform(),
        "bootstrap_available": BOOTSTRAP_PATH.exists(),
    }


def _detect_platform() -> str:
    if os.environ.get("PREFIX", "").endswith("com.termux/files/usr"):
        return "termux"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    for cmd, plat in [
        ("apt-get", "debian"), ("dnf", "fedora"), ("yum", "rhel"),
        ("pacman", "arch"), ("zypper", "suse"), ("apk", "alpine"),
        ("brew", "brew"),
    ]:
        if shutil.which(cmd):
            return plat
    return "generic"


def repair(tools: Optional[List[str]] = None) -> Dict[str, Any]:
    """Invoke aw-bootstrap.sh to (re)install missing tools."""
    if not BOOTSTRAP_PATH.exists():
        return {"ok": False, "error": "bin/aw-bootstrap.sh missing", "log": ""}
    if not shutil.which("bash"):
        return {"ok": False, "error": "bash not installed (Windows? use install.ps1)", "log": ""}
    args = ["bash", str(BOOTSTRAP_PATH), "install"]
    if tools:
        # Sanitize — allow only known tool names
        for t in tools:
            if not re.match(r"^[a-zA-Z0-9_.-]+$", t):
                return {"ok": False, "error": f"invalid tool name: {t}"}
        args += list(tools)
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "bootstrap timed out", "log": ""}
    log = (proc.stdout or "") + (proc.stderr or "")
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "log": log[-8000:],
        "doctor": doctor(),
    }


@dataclass
class ProbeResult:
    ok: bool = False
    url: str = ""
    final_url: str = ""
    filename: str = ""
    filesize: Optional[int] = None
    filesize_human: Optional[str] = None
    content_type: str = ""
    extractor: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
