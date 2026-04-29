# AW Downloader + FB Bulk Downloader

**Two tools, one launcher — no conflicts, all features preserved.**

---

## What's included

### 🎬 AW Downloader  (`ytdl.sh`)
- Arrow-key TUI with progress bars
- YouTube: single video / playlist / channel (Playlists · Uploads · Latest · Uncategorized)
- File hosting: Google Drive · Dropbox · Mega · MediaFire · 4Shared · OneDrive · GoFile · PixelDrain · WeTransfer · direct links
- Social video: Facebook · Instagram · TikTok · Twitter/X · Vimeo · Dailymotion + 1000+ sites (yt-dlp)
- Device-wide master archive (no duplicates across folders)
- Quality selector: Best / 4K / 1080p / 720p / 480p / 360p / MP3 / M4A
- Pause · Resume · Stop · Resume last session · Delete folder · Settings
- Web UI (`web.sh`) at `http://127.0.0.1:8765`

### 📘 FB Bulk Downloader  (`fb/app/fb_bulk_tool.py`)
- curses TUI — navigated with arrow keys + Enter
- URL queue: add one by one or import from a `.txt` file
- SQLite index (`index.db`) + CSV export (`index.csv`) — full history with title, uploader, date, path
- Duplicate prevention: archive file + file-ID scan + DB check
- `cookies.txt` support for private / region-locked Facebook videos
- Retry failed URLs with one keypress
- Rescan library — rebuilds index from `.info.json` files on disk
- Archive search by keyword, ID, or uploader
- Configurable: download directory, format, merge format, thumbnail, restrict filenames

---

## Directory structure

```
aw-downloader/
├── ytdl.sh                  # AW Downloader TUI  (main entry point)
├── ytdl_helper.py           # File probe helper (used by ytdl.sh)
├── web.sh                   # Web UI launcher
├── web.ps1                  # Web UI launcher (Windows PowerShell)
├── install.sh               # Installer for both tools
├── install.ps1              # Installer (Windows)
├── update.sh                # Updater for both tools
├── bin/
│   └── aw-bootstrap.sh      # Cross-platform dependency installer
├── webui/                   # Flask Web UI files
│   ├── server.py
│   ├── jobs.py
│   ├── utils.py
│   ├── requirements.txt
│   ├── static/
│   │   ├── app.js
│   │   ├── style.css
│   │   └── favicon.svg
│   └── templates/
│       └── index.html
├── fb/                      # FB Bulk Downloader (self-contained)
│   ├── app/
│   │   └── fb_bulk_tool.py  # Full FB TUI app
│   ├── data/
│   │   ├── config.json      # FB tool settings
│   │   ├── links.txt        # URL queue
│   │   ├── failed.txt       # Failed URLs
│   │   ├── archive.txt      # yt-dlp download archive
│   │   ├── index.csv        # CSV export of all downloads
│   │   ├── index.db         # SQLite index
│   │   └── logs/
│   │       └── run.log      # Run log
│   └── downloads/           # FB downloads (default location)
└── LICENSE
```

---

## Quick start

### Install once
```bash
bash install.sh
```

### Launch AW Downloader TUI (includes FB Bulk in menu)
```bash
awdl
# or
bash ytdl.sh
```

### Launch FB Bulk Downloader directly
```bash
awfb
# or
python3 fb/app/fb_bulk_tool.py
```

### Launch Web UI
```bash
awdl-web
# or
bash web.sh
```

---

## FB Bulk Downloader usage

Inside the `awdl` TUI, choose option **📘 FB Bulk Downloader** from the main menu.
Press `q` or `Esc` to return to the AW Downloader main menu.

### FB CLI mode (headless / scripting)
```bash
python3 fb/app/fb_bulk_tool.py add   "https://www.facebook.com/..."
python3 fb/app/fb_bulk_tool.py import /path/to/urls.txt
python3 fb/app/fb_bulk_tool.py run
python3 fb/app/fb_bulk_tool.py retry
python3 fb/app/fb_bulk_tool.py rescan
python3 fb/app/fb_bulk_tool.py search "keyword"
python3 fb/app/fb_bulk_tool.py status
```

### Facebook cookies
Some Facebook videos require login. Export cookies from your browser using the
**cookies.txt** extension, then set the path in FB Settings inside the tool.

---

## Update
```bash
bash update.sh
```
Updates: `pkg` packages · `yt-dlp` · pulls latest code from GitHub.

---

## Repair tools
```bash
bash bin/aw-bootstrap.sh doctor
```

---

## Requirements
| Tool | Required by |
|------|------------|
| `yt-dlp` | Both |
| `ffmpeg` | Both |
| `python3` | FB Bulk + Web UI |
| `curl` | AW Downloader (file hosts) |
| `megatools` | AW Downloader (Mega.nz) — optional |

---

## License
MIT — Ahmed Awad (github.com/ahmed-awad26)
