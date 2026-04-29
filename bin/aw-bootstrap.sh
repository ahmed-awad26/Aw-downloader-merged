#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#   AW Downloader  ·  Cross-platform bootstrapper
# ═══════════════════════════════════════════════════════════════
# Detects the host platform and installs every required tool
# with multiple fallback strategies. Sourced (or executed) by
# install.sh, web.sh and ytdl.sh — every entry-point can repair a
# broken environment without forcing the user to think about it.
#
#   Tools   : python3, pip, yt-dlp, ffmpeg, curl, git, jq,
#             unzip, megatools (optional), flask (pip)
#   Strategy: per-tool pipeline of installers; on every failure
#             we try the next strategy until the tool is functional.
# ───────────────────────────────────────────────────────────────

# Avoid double-sourcing
[ -n "${AW_BOOTSTRAP_LOADED:-}" ] && return 0 2>/dev/null
AW_BOOTSTRAP_LOADED=1

# ── Colors (no-op when not on a TTY) ─────────────────────────
if [ -t 1 ]; then
  C='\033[0;36m'; W='\033[1;37m'; G='\033[0;32m'
  R='\033[0;31m'; Y='\033[1;33m'; D='\033[2m'; RST='\033[0m'
else
  C=''; W=''; G=''; R=''; Y=''; D=''; RST=''
fi

aw_say()  { printf "${C}·${RST} %s\n" "$*"; }
aw_ok()   { printf "${G}✔${RST} %s\n" "$*"; }
aw_warn() { printf "${Y}⚠${RST} %s\n" "$*"; }
aw_err()  { printf "${R}✘${RST} %s\n" "$*" >&2; }
aw_step() { printf "\n${C}┌─${RST} ${W}%s${RST}\n" "$*"; }

# ── Detect platform ──────────────────────────────────────────
aw_detect_platform() {
  if [ -n "${PREFIX:-}" ] && [[ "$PREFIX" == *com.termux* ]]; then
    AW_PLATFORM="termux"
  elif [ "$(uname -s)" = "Darwin" ]; then
    AW_PLATFORM="macos"
  elif command -v apt-get >/dev/null 2>&1; then
    AW_PLATFORM="debian"
  elif command -v dnf >/dev/null 2>&1; then
    AW_PLATFORM="fedora"
  elif command -v yum >/dev/null 2>&1; then
    AW_PLATFORM="rhel"
  elif command -v pacman >/dev/null 2>&1; then
    AW_PLATFORM="arch"
  elif command -v zypper >/dev/null 2>&1; then
    AW_PLATFORM="suse"
  elif command -v apk >/dev/null 2>&1; then
    AW_PLATFORM="alpine"
  elif command -v brew >/dev/null 2>&1; then
    AW_PLATFORM="brew"
  else
    AW_PLATFORM="generic"
  fi
  export AW_PLATFORM
}

aw_platform_name() {
  case "$AW_PLATFORM" in
    termux)  echo "Termux (Android)";;
    macos)   echo "macOS";;
    debian)  echo "Debian / Ubuntu / Mint";;
    fedora)  echo "Fedora";;
    rhel)    echo "RHEL / CentOS / Rocky";;
    arch)    echo "Arch / Manjaro";;
    suse)    echo "openSUSE";;
    alpine)  echo "Alpine";;
    brew)    echo "Homebrew (Linux)";;
    *)       echo "generic Unix";;
  esac
}

# ── sudo / privilege helper ──────────────────────────────────
aw_sudo() {
  if [ "$AW_PLATFORM" = "termux" ] || [ "$(id -u)" = "0" ]; then
    "$@"; return $?
  fi
  if command -v sudo >/dev/null 2>&1; then
    sudo "$@"; return $?
  fi
  aw_warn "sudo not available; running unprivileged: $*"
  "$@"
}

# ── Functional tests for each tool ───────────────────────────
# A tool is "OK" only if it actually works — `command -v` alone
# lies (e.g. broken ffmpeg link or a stub script).
aw_is_ok() {
  case "$1" in
    python3)  python3 --version >/dev/null 2>&1 ;;
    pip)      python3 -m pip --version >/dev/null 2>&1 ;;
    yt-dlp)   command -v yt-dlp >/dev/null && yt-dlp --version >/dev/null 2>&1 ;;
    ffmpeg)   command -v ffmpeg >/dev/null && ffmpeg -version >/dev/null 2>&1 ;;
    curl)     command -v curl  >/dev/null && curl  --version >/dev/null 2>&1 ;;
    git)      command -v git   >/dev/null && git   --version >/dev/null 2>&1 ;;
    jq)       command -v jq    >/dev/null && jq    --version >/dev/null 2>&1 ;;
    unzip)    command -v unzip >/dev/null && unzip -h >/dev/null 2>&1 ;;
    megatools)
              command -v megadl >/dev/null 2>&1 || command -v mega-get >/dev/null 2>&1 ;;
    flask)    python3 -c "import flask" >/dev/null 2>&1 ;;
    requests) python3 -c "import requests" >/dev/null 2>&1 ;;
    *)        command -v "$1" >/dev/null 2>&1 ;;
  esac
}

# ── Native package manager ──────────────────────────────────
aw_pkg_install() {
  local pkg="$1"
  case "$AW_PLATFORM" in
    termux)
      DEBIAN_FRONTEND=noninteractive pkg install -y "$pkg" 2>&1 | tail -5
      ;;
    debian)
      aw_sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq 2>&1 | tail -3
      aw_sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$pkg" 2>&1 | tail -5
      ;;
    fedora)
      aw_sudo dnf install -y "$pkg" 2>&1 | tail -5
      ;;
    rhel)
      aw_sudo yum install -y "$pkg" 2>&1 | tail -5
      ;;
    arch)
      aw_sudo pacman -S --noconfirm --needed "$pkg" 2>&1 | tail -5
      ;;
    suse)
      aw_sudo zypper --non-interactive install "$pkg" 2>&1 | tail -5
      ;;
    alpine)
      aw_sudo apk add --no-progress "$pkg" 2>&1 | tail -5
      ;;
    macos|brew)
      brew install "$pkg" 2>&1 | tail -5
      ;;
    *)
      aw_warn "no package manager detected for $pkg"
      return 127
      ;;
  esac
}

# ── Map a logical tool name → distro-specific package(s) ─────
aw_pkg_names_for() {
  local tool="$1"
  case "$AW_PLATFORM:$tool" in
    termux:python3)         echo "python" ;;
    termux:pip)             echo "python" ;;
    termux:yt-dlp)          echo "" ;;        # via pip only
    termux:ffmpeg)          echo "ffmpeg" ;;
    termux:curl)            echo "curl" ;;
    termux:git)             echo "git" ;;
    termux:jq)              echo "jq" ;;
    termux:unzip)           echo "unzip" ;;
    termux:megatools)       echo "megatools" ;;

    debian:python3)         echo "python3 python3-venv python3-pip" ;;
    debian:pip)             echo "python3-pip" ;;
    debian:yt-dlp)          echo "yt-dlp" ;;
    debian:ffmpeg)          echo "ffmpeg" ;;
    debian:curl)            echo "curl ca-certificates" ;;
    debian:git)             echo "git" ;;
    debian:jq)              echo "jq" ;;
    debian:unzip)           echo "unzip" ;;
    debian:megatools)       echo "megatools" ;;

    fedora:python3|rhel:python3) echo "python3 python3-pip" ;;
    fedora:pip|rhel:pip)         echo "python3-pip" ;;
    fedora:yt-dlp)               echo "yt-dlp" ;;
    fedora:ffmpeg|rhel:ffmpeg)   echo "ffmpeg" ;;
    fedora:curl|rhel:curl)       echo "curl ca-certificates" ;;
    fedora:git|rhel:git)         echo "git" ;;
    fedora:jq|rhel:jq)           echo "jq" ;;
    fedora:unzip|rhel:unzip)     echo "unzip" ;;
    fedora:megatools|rhel:megatools) echo "megatools" ;;

    arch:python3)           echo "python python-pip" ;;
    arch:pip)               echo "python-pip" ;;
    arch:yt-dlp)            echo "yt-dlp" ;;
    arch:ffmpeg)            echo "ffmpeg" ;;
    arch:curl)              echo "curl ca-certificates" ;;
    arch:git)               echo "git" ;;
    arch:jq)                echo "jq" ;;
    arch:unzip)             echo "unzip" ;;
    arch:megatools)         echo "megatools" ;;

    suse:python3)           echo "python3 python3-pip" ;;
    suse:pip)               echo "python3-pip" ;;
    suse:yt-dlp)            echo "yt-dlp" ;;
    suse:ffmpeg)            echo "ffmpeg" ;;
    suse:curl)              echo "curl" ;;
    suse:git)               echo "git" ;;
    suse:jq)                echo "jq" ;;
    suse:unzip)             echo "unzip" ;;

    alpine:python3)         echo "python3 py3-pip" ;;
    alpine:pip)             echo "py3-pip" ;;
    alpine:yt-dlp)          echo "yt-dlp" ;;
    alpine:ffmpeg)          echo "ffmpeg" ;;
    alpine:curl)            echo "curl ca-certificates" ;;
    alpine:git)             echo "git" ;;
    alpine:jq)              echo "jq" ;;
    alpine:unzip)           echo "unzip" ;;

    macos:python3|brew:python3) echo "python" ;;
    macos:pip|brew:pip)         echo "python" ;;
    macos:yt-dlp|brew:yt-dlp)   echo "yt-dlp" ;;
    macos:ffmpeg|brew:ffmpeg)   echo "ffmpeg" ;;
    macos:curl|brew:curl)       echo "curl" ;;
    macos:git|brew:git)         echo "git" ;;
    macos:jq|brew:jq)           echo "jq" ;;
    macos:unzip|brew:unzip)     echo "" ;;   # builtin
    macos:megatools|brew:megatools) echo "megatools" ;;

    *)                      echo "$tool" ;;
  esac
}

# ── Strategy 1: native package manager ───────────────────────
aw_strat_native() {
  local tool="$1"
  local pkgs; pkgs=$(aw_pkg_names_for "$tool")
  [ -z "$pkgs" ] && return 1
  for p in $pkgs; do
    aw_say "  trying $AW_PLATFORM package: $p"
    aw_pkg_install "$p" || aw_warn "  $p didn't install cleanly"
  done
  aw_is_ok "$tool"
}

# ── Strategy 2: pip (preferred for yt-dlp) ────────────────────
aw_strat_pip() {
  local tool="$1"
  aw_is_ok pip || return 1
  case "$tool" in
    yt-dlp)
      python3 -m pip install --upgrade --quiet --user yt-dlp 2>/dev/null \
        || python3 -m pip install --upgrade --quiet yt-dlp 2>/dev/null \
        || python3 -m pip install --upgrade --quiet --break-system-packages yt-dlp 2>/dev/null
      _aw_user_bin_to_path
      ;;
    flask|requests)
      python3 -m pip install --upgrade --quiet "$tool" 2>/dev/null \
        || python3 -m pip install --upgrade --quiet --user "$tool" 2>/dev/null \
        || python3 -m pip install --upgrade --quiet --break-system-packages "$tool" 2>/dev/null
      ;;
    *)
      return 1
      ;;
  esac
  aw_is_ok "$tool"
}

# ── Strategy 3: static binaries (yt-dlp, ffmpeg) ──────────────
aw_strat_static_yt_dlp() {
  command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1 || return 1
  local dst="$HOME/.local/bin/yt-dlp"
  mkdir -p "$(dirname "$dst")"
  local url="https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
  aw_say "  fetching static yt-dlp binary"
  if command -v curl >/dev/null 2>&1; then
    curl -L --fail --silent -o "$dst" "$url" || return 1
  else
    wget -q -O "$dst" "$url" || return 1
  fi
  chmod +x "$dst"
  _aw_user_bin_to_path
  aw_is_ok yt-dlp
}

aw_strat_static_ffmpeg() {
  command -v curl >/dev/null 2>&1 || return 1
  case "$(uname -m)" in
    x86_64|amd64) arch=amd64 ;;
    aarch64|arm64) arch=arm64 ;;
    *) return 1 ;;
  esac
  local dst_dir="$HOME/.local/bin"
  mkdir -p "$dst_dir"
  local tarball="/tmp/aw-ffmpeg.tar.xz"
  aw_say "  fetching static ffmpeg binary"
  curl -L --fail --silent \
    -o "$tarball" \
    "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-${arch}-static.tar.xz" \
    || return 1
  local tmpdir; tmpdir=$(mktemp -d)
  tar -xJf "$tarball" -C "$tmpdir" 2>/dev/null || { rm -rf "$tmpdir" "$tarball"; return 1; }
  local bin; bin=$(find "$tmpdir" -maxdepth 2 -name ffmpeg -type f | head -1)
  [ -n "$bin" ] && cp "$bin" "$dst_dir/ffmpeg" && chmod +x "$dst_dir/ffmpeg"
  rm -rf "$tmpdir" "$tarball"
  _aw_user_bin_to_path
  aw_is_ok ffmpeg
}

# Add ~/.local/bin to PATH for the current session AND future shells
_aw_user_bin_to_path() {
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) export PATH="$HOME/.local/bin:$PATH" ;;
  esac
  for rc in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc"; do
    [ -e "$rc" ] || continue
    grep -q '\.local/bin' "$rc" 2>/dev/null \
      || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$rc"
  done
}

# ── Strategy 4: per-platform package alternatives ────────────
# E.g. on Debian, ffmpeg is in a separate non-free repo on some
# images; on Alpine, edge community is sometimes needed.
aw_strat_extras() {
  local tool="$1"
  case "$AW_PLATFORM:$tool" in
    debian:ffmpeg)
      aw_sudo apt-get install -y -qq --fix-missing ffmpeg 2>&1 | tail -3
      ;;
    termux:ffmpeg)
      DEBIAN_FRONTEND=noninteractive pkg install -y --fix-broken ffmpeg 2>&1 | tail -3 || true
      ;;
    *)
      return 1
      ;;
  esac
  aw_is_ok "$tool"
}

# ── Composite installer: try every strategy in order ─────────
aw_install() {
  local tool="$1"
  if aw_is_ok "$tool"; then
    aw_ok "$tool already OK"
    return 0
  fi
  aw_step "Installing $tool"

  local strategies=()
  case "$tool" in
    yt-dlp)   strategies=(aw_strat_native aw_strat_pip aw_strat_static_yt_dlp) ;;
    ffmpeg)   strategies=(aw_strat_native aw_strat_extras aw_strat_static_ffmpeg) ;;
    flask|requests) strategies=(aw_strat_pip aw_strat_native) ;;
    python3|pip|curl|git|jq|unzip|megatools)
              strategies=(aw_strat_native aw_strat_extras) ;;
    *)        strategies=(aw_strat_native) ;;
  esac

  for s in "${strategies[@]}"; do
    if "$s" "$tool" 2>/dev/null; then
      if aw_is_ok "$tool"; then
        aw_ok "$tool installed via $s"
        return 0
      fi
    fi
  done
  aw_err "Could not install $tool with any known method"
  return 1
}

# ── Bulk install for the project ─────────────────────────────
# Args: optional list of tools to (re)check. Defaults to the full
# stack used by AW Downloader.
aw_install_all() {
  aw_detect_platform
  aw_say "Detected platform: $(aw_platform_name)"

  local tools=("$@")
  if [ ${#tools[@]} -eq 0 ]; then
    tools=(python3 pip curl git ffmpeg yt-dlp jq unzip flask requests)
  fi

  local missing=()
  for t in "${tools[@]}"; do
    aw_install "$t" || missing+=("$t")
  done

  if [ ${#missing[@]} -gt 0 ]; then
    aw_warn "Some tools are still missing: ${missing[*]}"
    return 1
  fi
  aw_ok "All required tools are available."
  return 0
}

# ── Doctor: report status without changing anything ─────────
aw_doctor() {
  aw_detect_platform
  local tools=(python3 pip yt-dlp ffmpeg curl git jq unzip flask megatools)
  local rc=0
  for t in "${tools[@]}"; do
    if aw_is_ok "$t"; then
      printf "${G}✔${RST} %-10s OK\n" "$t"
    else
      printf "${R}✘${RST} %-10s missing or broken\n" "$t"
      [ "$t" = "megatools" ] || rc=1
    fi
  done
  return $rc
}

# ── Convenience: run aw_install_all when sourced standalone ─
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  case "${1:-install}" in
    install)  aw_install_all "${@:2}";;
    doctor)   aw_doctor "${@:2}";;
    detect)   aw_detect_platform; printf "%s\n" "$(aw_platform_name)";;
    *)
      cat <<HELP
aw-bootstrap.sh — install/repair AW Downloader dependencies.

Usage:
  bash aw-bootstrap.sh                 # install everything
  bash aw-bootstrap.sh install <tool>… # install a subset
  bash aw-bootstrap.sh doctor          # report missing/broken tools
  bash aw-bootstrap.sh detect          # print detected platform
HELP
      ;;
  esac
fi
