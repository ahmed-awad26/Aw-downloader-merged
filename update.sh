#!/data/data/com.termux/files/usr/bin/bash
# update.sh — Self-updater for AW Downloader + FB Bulk Tool

RED='\033[0;31m'; GREEN='\033[0;32m'; CYAN='\033[0;36m'
WHITE='\033[1;37m'; RESET='\033[0m'; BOLD='\033[1m'

echo -e "${CYAN}${BOLD}"
echo "  ╔══════════════════════════════════════════╗"
echo "  ║   🔄 AW Downloader + FB Bulk — Updater  ║"
echo "  ╚══════════════════════════════════════════╝"
echo -e "${RESET}"

# Update pkg packages
echo -e "  ${WHITE}Updating packages...${RESET}"
pkg update -y 2>/dev/null
pkg upgrade -y 2>/dev/null
echo -e "  ${GREEN}✔ Packages updated${RESET}"

# Update yt-dlp
echo -e "  ${WHITE}Updating yt-dlp...${RESET}"
pip install --upgrade yt-dlp 2>&1 | tail -2
echo -e "  ${GREEN}✔ yt-dlp → v$(yt-dlp --version 2>/dev/null || echo 'unknown')${RESET}"

# Update from git if available
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "$SCRIPT_DIR/.git" ]; then
  echo -e "  ${WHITE}Updating from GitHub...${RESET}"
  cd "$SCRIPT_DIR"
  git pull origin main 2>&1 | tail -3
  echo -e "  ${GREEN}✔ Code updated${RESET}"
fi

echo ""
echo -e "  ${GREEN}${BOLD}✅ Update complete!${RESET}"
echo -e "  ${CYAN}Current yt-dlp version: $(yt-dlp --version 2>/dev/null || echo 'unknown')${RESET}"
