#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#   AW Downloader  ·  Web UI launcher  (cross-platform)
#   Starts the Flask web UI at http://127.0.0.1:8765 by default.
#   Auto-installs any missing dependency on first run.
# ═══════════════════════════════════════════════════════════════

set -e

if [ -t 1 ]; then
  C='\033[0;36m'; W='\033[1;37m'; G='\033[0;32m'
  R='\033[0;31m'; Y='\033[1;33m'; D='\033[2m'; RST='\033[0m'
else
  C=''; W=''; G=''; R=''; Y=''; D=''; RST=''
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${AWDL_WEB_HOST:-127.0.0.1}"
PORT="${AWDL_WEB_PORT:-8765}"
DEBUG="${AWDL_WEB_DEBUG:-}"
SKIP_BOOTSTRAP="${AWDL_SKIP_BOOTSTRAP:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host)             HOST="$2"; shift 2 ;;
    --port)             PORT="$2"; shift 2 ;;
    --debug)            DEBUG=1; shift ;;
    --public)           HOST="0.0.0.0"; shift ;;
    --skip-bootstrap)   SKIP_BOOTSTRAP=1; shift ;;
    -h|--help)
      cat <<HELP
Usage: bash web.sh [--host HOST] [--port PORT] [--public] [--debug] [--skip-bootstrap]
  --host             Bind address (default: 127.0.0.1)
  --port             Port (default: 8765)
  --public           Bind 0.0.0.0 — accessible from the local network
  --debug            Flask debug mode (verbose, auto-reload)
  --skip-bootstrap   Don't auto-install missing dependencies

Environment: AWDL_WEB_HOST, AWDL_WEB_PORT, AWDL_WEB_DEBUG, AWDL_SKIP_BOOTSTRAP
HELP
      exit 0 ;;
    *) printf "${R}Unknown arg:${RST} %s\n" "$1"; exit 1 ;;
  esac
done

# ── Source the cross-platform bootstrap (auto-install missing) ──
if [ -z "$SKIP_BOOTSTRAP" ] && [ -f "$SCRIPT_DIR/bin/aw-bootstrap.sh" ]; then
  # shellcheck source=bin/aw-bootstrap.sh
  . "$SCRIPT_DIR/bin/aw-bootstrap.sh"
  aw_detect_platform
  for tool in python3 pip flask yt-dlp ffmpeg curl; do
    if ! aw_is_ok "$tool"; then
      printf "${Y}⚠${RST}  %s is missing — attempting to install…\n" "$tool"
      aw_install "$tool" || printf "${R}✘${RST}  could not install %s automatically\n" "$tool"
    fi
  done
fi

if ! command -v python3 >/dev/null 2>&1; then
  printf "${R}python3 not found.${RST}  Please install Python 3 and re-run.\n" >&2
  exit 127
fi

# Ensure ~/.local/bin is on PATH (yt-dlp may have been installed there)
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac

cd "$SCRIPT_DIR"

printf "${C}\n"
printf "  ╔══════════════════════════════════════════════════════╗\n"
printf "  ║   ${W}AW Downloader · Web UI${C}                            ║\n"
printf "  ║   ${D}listening on${RST}${C}  http://%s:%s\n" "$HOST" "$PORT"
printf "  ║   ${D}Stop with Ctrl-C${RST}${C}\n"
printf "  ╚══════════════════════════════════════════════════════╝${RST}\n\n"

export AWDL_WEB_HOST="$HOST" AWDL_WEB_PORT="$PORT"
[ -n "$DEBUG" ] && export AWDL_WEB_DEBUG=1

exec python3 -m webui.server --host "$HOST" --port "$PORT" ${DEBUG:+--debug}
