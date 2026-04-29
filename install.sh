#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#   AW Downloader + FB Bulk  ·  v3.1  ·  Merged Installer
#   Author  : Ahmed Awad  (github.com/ahmed-awad26)
#   License : MIT
# ═══════════════════════════════════════════════════════════════
#
# Installs all dependencies for both tools:
#   • AW Downloader  (ytdl.sh + Web UI)
#   • FB Bulk Downloader  (fb/app/fb_bulk_tool.py)
#
# Preserves original Termux storage flow, awdl shortcut,
# awdl-web shortcut, and git init from the original install.sh.
# ═══════════════════════════════════════════════════════════════

set -e

C='\033[0;36m'; W='\033[1;37m'; G='\033[0;32m'
R='\033[0;31m'; Y='\033[1;33m'; D='\033[2m'; RST='\033[0m'

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Source the cross-platform bootstrap library ──────────────
# shellcheck source=bin/aw-bootstrap.sh
. "$SCRIPT_DIR/bin/aw-bootstrap.sh"
aw_detect_platform

# ── Banner ───────────────────────────────────────────────────
show_banner() {
  clear 2>/dev/null || printf '\033[2J\033[H'
  printf "${C}\n"
  printf "  ╔══════════════════════════════════════════════════════╗\n"
  printf "  ║                                                      ║\n"
  printf "  ║   ${W} █████╗ ██╗    ██╗${C}                               ║\n"
  printf "  ║   ${W}██╔══██╗██║    ██║${C}                               ║\n"
  printf "  ║   ${W}███████║██║ █╗ ██║${C}  ${D}Downloader + FB  v3.1${RST}${C}        ║\n"
  printf "  ║   ${W}██╔══██║██║███╗██║${C}  ${D}by Ahmed Awad${RST}${C}                ║\n"
  printf "  ║   ${W}██║  ██║╚███╔███╔╝${C}  ${D}github.com/ahmed-awad26${RST}${C}      ║\n"
  printf "  ║   ${W}╚═╝  ╚═╝ ╚══╝╚══╝${C}                               ║\n"
  printf "  ║                                                      ║\n"
  printf "  ╚══════════════════════════════════════════════════════╝${RST}\n\n"
}

step() { printf "\n  ${C}┌─${RST} ${W}%s${RST}\n" "$1"; }
ok()   { printf "  ${G}✔${RST}  %s\n" "$1"; }
warn() { printf "  ${Y}⚠${RST}  %s\n" "$1"; }
err()  { printf "  ${R}✘${RST}  %s\n" "$1"; }
info() { printf "  ${D}·  %s${RST}\n" "$1"; }

progress_bar() {
  local msg="$1" n="$2" total="$3"
  local pct=$(( n * 100 / total ))
  local filled=$(( pct * 30 / 100 ))
  local bar="" i
  for (( i=0; i<filled;  i++ )); do bar+="█"; done
  for (( i=filled; i<30; i++ )); do bar+="░"; done
  printf "\r\033[K  ${C}[${G}%s${C}]${RST} ${W}%3d%%${RST}  ${D}%s${RST}" "$bar" "$pct" "$msg"
}

show_banner
printf "  ${W}Starting installation...${RST}\n"
printf "  ${D}Detected platform: ${RST}${C}%s${RST}\n\n" "$(aw_platform_name)"

# ═══════════════════════════════════════════════════════════════
# 1. Termux-specific storage permission flow (preserved as-is)
# ═══════════════════════════════════════════════════════════════
SDCARD=""
if [ "$AW_PLATFORM" = "termux" ]; then
  step "Requesting storage permission (Termux)"
  printf "\n  ${Y}⚠${RST}  Storage access is needed to save downloads.\n"
  printf "  ${D}A dialog will appear — tap ${G}ALLOW${D} to continue.${RST}\n\n"
  printf "  ${C}Press ENTER to request storage permission...${RST} "
  read -r

  termux-setup-storage 2>/dev/null || true
  info "Waiting for permission..."
  sleep 3

  STORAGE_OK=false
  for _d in "$HOME/storage/shared" "/sdcard" "/storage/emulated/0"; do
    [ -d "$_d" ] && [ -w "$_d" ] && { STORAGE_OK=true; SDCARD="$_d"; break; }
  done

  if [ "$STORAGE_OK" = false ]; then
    err "Storage permission not granted."
    printf "\n  ${Y}Fixes:${RST}\n"
    printf "  ${D}1. Settings → Apps → Termux → Permissions → Storage → Allow${RST}\n"
    printf "  ${D}2. Restart Termux and run install.sh again${RST}\n"
    printf "  ${D}3. Android 11+: grant 'All files access'${RST}\n\n"
    printf "  ${C}Continue with Termux internal storage only? [y/n]:${RST} "
    read -r fb
    if [[ "$fb" =~ ^[Yy]$ ]]; then
      SDCARD="$HOME/downloads"; mkdir -p "$SDCARD"
      warn "Downloads will save to: $SDCARD"
    else
      err "Installation cancelled."; exit 1
    fi
  fi
  ok "Storage granted → $SDCARD"
else
  step "Detecting download root"
  for _d in "$HOME/Downloads" "$HOME/downloads" "$HOME"; do
    [ -d "$_d" ] && [ -w "$_d" ] && { SDCARD="$_d"; break; }
  done
  SDCARD="${SDCARD:-$HOME}"
  ok "Default download root → $SDCARD/Download/AW-DL"
fi

# ═══════════════════════════════════════════════════════════════
# 2. Upgrade existing OS packages (best effort)
# ═══════════════════════════════════════════════════════════════
step "Upgrading OS packages (best-effort)"
warn "This may take a few minutes — failures are non-fatal."
case "$AW_PLATFORM" in
  termux)
    DEBIAN_FRONTEND=noninteractive pkg upgrade -y 2>&1 \
      | grep -E "upgraded|newly installed|error" | tail -5 || true ;;
  debian)
    aw_sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq 2>&1 | tail -3 || true ;;
  fedora) aw_sudo dnf -y upgrade --refresh 2>&1 | tail -3 || true ;;
  rhel)   aw_sudo yum -y update 2>&1 | tail -3 || true ;;
  arch)   aw_sudo pacman -Syu --noconfirm 2>&1 | tail -3 || true ;;
  suse)   aw_sudo zypper --non-interactive refresh 2>&1 | tail -3 || true ;;
  alpine) aw_sudo apk update 2>&1 | tail -3 || true ;;
  macos|brew) command -v brew >/dev/null 2>&1 && brew update 2>&1 | tail -3 || true ;;
  *)      info "no package manager detected — skipping system upgrade" ;;
esac
ok "OS packages refreshed"

# ═══════════════════════════════════════════════════════════════
# 3. Install required tools via the multi-fallback bootstrap
# ═══════════════════════════════════════════════════════════════
step "Installing required tools (AW Downloader + FB Bulk)"

REQUIRED_TOOLS=(python3 pip curl git ffmpeg yt-dlp jq unzip flask requests)
TOTAL_PKG=${#REQUIRED_TOOLS[@]}
count=0
FAILED=()
for tool in "${REQUIRED_TOOLS[@]}"; do
  (( count++ ))
  progress_bar "$tool" "$count" "$TOTAL_PKG"
  printf "\n"
  if ! aw_install "$tool"; then
    FAILED+=("$tool")
  fi
done
echo ""

if [ ${#FAILED[@]} -gt 0 ]; then
  warn "Some tools could not be installed automatically: ${FAILED[*]}"
  warn "You can re-run installer or open the Web UI → System → Doctor to retry."
else
  ok "All required tools installed"
fi

# ── Optional: megatools (only used for Mega.nz links) ───────
step "Installing optional tools (megatools)"
aw_install megatools || warn "megatools not installed — Mega.nz links won't work; the rest still works fine."

# ── FB Bulk Tool: ensure data directories exist ─────────────
step "Setting up FB Bulk Downloader data directories"
FB_DIR="$SCRIPT_DIR/fb"
mkdir -p "$FB_DIR/app" "$FB_DIR/data/logs" "$FB_DIR/downloads"
for f in archive.txt failed.txt links.txt; do
  touch "$FB_DIR/data/$f"
done
touch "$FB_DIR/data/logs/run.log"
ok "FB data directories ready → $FB_DIR/data"

# ═══════════════════════════════════════════════════════════════
# 4. Verify everything actually works
# ═══════════════════════════════════════════════════════════════
step "Verifying tools"
ALL_OK=true
for tool in python3 ffmpeg yt-dlp curl git; do
  if aw_is_ok "$tool"; then
    case "$tool" in
      ffmpeg) ver=$(ffmpeg -version 2>/dev/null | head -1 | awk '{print $3}') ;;
      *)      ver=$("$tool" --version 2>/dev/null | head -1 | awk '{print $NF}') ;;
    esac
    ok "$tool  ${D}${ver:-OK}${RST}"
  else
    err "$tool  NOT FOUND"; ALL_OK=false
  fi
done
[ "$ALL_OK" = false ] && warn "Some tools missing — re-run installer or use Web UI Doctor to repair."

# ═══════════════════════════════════════════════════════════════
# 5. Make scripts executable
# ═══════════════════════════════════════════════════════════════
chmod +x "$SCRIPT_DIR/ytdl.sh"             2>/dev/null || true
chmod +x "$SCRIPT_DIR/web.sh"              2>/dev/null || true
chmod +x "$SCRIPT_DIR/update.sh"           2>/dev/null || true
chmod +x "$SCRIPT_DIR/ytdl_helper.py"      2>/dev/null || true
chmod +x "$SCRIPT_DIR/bin/aw-bootstrap.sh" 2>/dev/null || true
chmod +x "$SCRIPT_DIR/fb/app/fb_bulk_tool.py" 2>/dev/null || true

# ═══════════════════════════════════════════════════════════════
# 6. Create global shortcuts
# ═══════════════════════════════════════════════════════════════
step "Creating global shortcuts"

if [ -n "${PREFIX:-}" ] && [ -w "$PREFIX/bin" ]; then
  BIN_DIR="$PREFIX/bin"
elif [ -d "/usr/local/bin" ] && [ -w "/usr/local/bin" ]; then
  BIN_DIR="/usr/local/bin"
elif [ "$(id -u)" = "0" ]; then
  BIN_DIR="/usr/local/bin"; mkdir -p "$BIN_DIR"
else
  BIN_DIR="$HOME/.local/bin"; mkdir -p "$BIN_DIR"
fi

# awdl — main TUI (AW Downloader + FB Bulk via menu)
cat > "$BIN_DIR/awdl" <<SHORTCUT_EOF
#!/usr/bin/env bash
cd "$SCRIPT_DIR"
exec bash ytdl.sh "\$@"
SHORTCUT_EOF
chmod +x "$BIN_DIR/awdl"
ok "Shortcut created → ${W}awdl${RST}  (main TUI — AW + FB)"

# awdl-web — web UI
cat > "$BIN_DIR/awdl-web" <<WEB_EOF
#!/usr/bin/env bash
cd "$SCRIPT_DIR"
exec bash web.sh "\$@"
WEB_EOF
chmod +x "$BIN_DIR/awdl-web"
ok "Shortcut created → ${W}awdl-web${RST}  (browser Web UI)"

# awfb — direct FB Bulk shortcut (optional convenience)
cat > "$BIN_DIR/awfb" <<FB_EOF
#!/usr/bin/env bash
cd "$SCRIPT_DIR"
PY=python3; command -v python3 >/dev/null 2>&1 || PY=python
exec "\$PY" fb/app/fb_bulk_tool.py "\$@"
FB_EOF
chmod +x "$BIN_DIR/awfb"
ok "Shortcut created → ${W}awfb${RST}   (FB Bulk Downloader direct)"

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) warn "$BIN_DIR is not on PATH — add it to your shell rc:" ;;
esac

# ═══════════════════════════════════════════════════════════════
# 7. Save config
# ═══════════════════════════════════════════════════════════════
case "$AW_PLATFORM" in
  termux) DEFAULT_ROOT="$SDCARD/Download/AW-DL" ;;
  *)      DEFAULT_ROOT="$SDCARD/Download/AW-DL" ;;
esac
mkdir -p "$DEFAULT_ROOT" 2>/dev/null || true

cat > "$SCRIPT_DIR/.config" <<CONF_EOF
SDCARD="$SDCARD"
DOWNLOAD_ROOT="$DEFAULT_ROOT"
AW_PLATFORM="$AW_PLATFORM"
CONF_EOF
ok "Config saved → $DEFAULT_ROOT"

# ═══════════════════════════════════════════════════════════════
# 8. Git init (preserves the original behaviour)
# ═══════════════════════════════════════════════════════════════
step "Initializing Git repo"
cd "$SCRIPT_DIR"
if aw_is_ok git; then
  [ ! -d ".git" ] && git init -q && ok "Git initialized" || ok "Git already initialized"
  if ! git config user.email 2>/dev/null | grep -q @ ; then
    git config user.email "aw-downloader@local" 2>/dev/null || true
    git config user.name  "Ahmed Awad"          2>/dev/null || true
  fi
  git add -A 2>/dev/null || true
  if git diff --cached --quiet 2>/dev/null; then
    ok "No new changes"
  else
    git commit -q -m "AW Downloader v3.1 + FB Bulk Downloader — Merged" 2>/dev/null \
      && ok "Git commit created" || warn "Git commit skipped"
  fi
else
  info "git not available — skipping repo init"
fi

printf "\n  ${D}To push to GitHub:${RST}\n"
printf "  ${D}  git remote add origin https://github.com/ahmed-awad26/aw-downloader.git${RST}\n"
printf "  ${D}  git push -u origin main${RST}\n"

# ═══════════════════════════════════════════════════════════════
# Done
# ═══════════════════════════════════════════════════════════════
printf "\n"
printf "  ${G}╔══════════════════════════════════════════════════════╗${RST}\n"
printf "  ${G}║   ✔  Installation complete!                         ║${RST}\n"
printf "  ${G}╠══════════════════════════════════════════════════════╣${RST}\n"
printf "  ${G}║${RST}   ${D}TUI (terminal)  :${RST}  ${W}awdl${RST}  ${D}or${RST}  ${W}bash ytdl.sh${RST}            ${G}║${RST}\n"
printf "  ${G}║${RST}   ${D}FB Bulk direct  :${RST}  ${W}awfb${RST}  ${D}or${RST}  ${W}python3 fb/app/fb_bulk_tool.py${RST} ${G}║${RST}\n"
printf "  ${G}║${RST}   ${D}Web UI (browser):${RST}  ${W}awdl-web${RST}  ${D}or${RST}  ${W}bash web.sh${RST}        ${G}║${RST}\n"
printf "  ${G}║${RST}   ${D}Default URL     :${RST}  ${W}http://127.0.0.1:8765${RST}             ${G}║${RST}\n"
printf "  ${G}║${RST}   ${D}Repair tools   :${RST}  ${W}bash bin/aw-bootstrap.sh doctor${RST}    ${G}║${RST}\n"
printf "  ${G}╚══════════════════════════════════════════════════════╝${RST}\n\n"

if [ -t 0 ]; then
  printf "  ${C}[1]${RST} Launch TUI now    ${C}[2]${RST} Launch Web UI now    ${C}[3]${RST} Exit\n"
  printf "  Choose: "
  read -r choice
  case "$choice" in
    1) exec bash "$SCRIPT_DIR/ytdl.sh" ;;
    2) exec bash "$SCRIPT_DIR/web.sh" ;;
    *) exit 0 ;;
  esac
fi
