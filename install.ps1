#requires -Version 5.1
<#
═══════════════════════════════════════════════════════════════
  AW Downloader · v3.1 · Windows installer
  Author : Ahmed Awad  (github.com/ahmed-awad26)
  License: MIT
═══════════════════════════════════════════════════════════════

Installs every dependency on Windows 10 / 11 / Server with multiple
fallback strategies (winget → choco → scoop → direct binary download).
Creates `awdl.cmd` and `awdl-web.cmd` shortcuts in a per-user bin
folder ($env:USERPROFILE\.aw\bin) and adds it to PATH.
#>

[CmdletBinding()]
param(
    [switch]$SkipUpdate,
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Continue'

# ── Cosmetics ────────────────────────────────────────────────
function Write-Step($m){ Write-Host "`n┌─ $m" -ForegroundColor Cyan }
function Write-Ok($m)  { Write-Host "✔  $m" -ForegroundColor Green }
function Write-Warn2($m){ Write-Host "⚠  $m" -ForegroundColor Yellow }
function Write-Err($m) { Write-Host "✘  $m" -ForegroundColor Red }
function Write-Info($m){ Write-Host "·  $m" -ForegroundColor DarkGray }

function Show-Banner {
    Clear-Host
    Write-Host @"
  ╔══════════════════════════════════════════════════════╗
  ║                                                      ║
  ║    █████╗ ██╗    ██╗                                 ║
  ║   ██╔══██╗██║    ██║                                 ║
  ║   ███████║██║ █╗ ██║   AW Downloader  v3.1          ║
  ║   ██╔══██║██║███╗██║   by Ahmed Awad                ║
  ║   ██║  ██║╚███╔███╔╝   github.com/ahmed-awad26      ║
  ║   ╚═╝  ╚═╝ ╚══╝╚══╝                                  ║
  ║                                                      ║
  ╚══════════════════════════════════════════════════════╝
"@ -ForegroundColor Cyan
}

# ── Tool tests (functional, not just Get-Command) ────────────
function Test-Tool($name) {
    try {
        switch ($name) {
            'python'  { (& python --version) 2>$null; return ($LASTEXITCODE -eq 0) }
            'pip'     { (& python -m pip --version) 2>$null; return ($LASTEXITCODE -eq 0) }
            'yt-dlp'  { (& yt-dlp --version) 2>$null; return ($LASTEXITCODE -eq 0) }
            'ffmpeg'  { (& ffmpeg -version) 2>$null; return ($LASTEXITCODE -eq 0) }
            'curl'    { (& curl --version) 2>$null; return ($LASTEXITCODE -eq 0) }
            'git'     { (& git --version) 2>$null; return ($LASTEXITCODE -eq 0) }
            'flask'   { (& python -c 'import flask') 2>$null; return ($LASTEXITCODE -eq 0) }
            default   { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }
        }
    } catch { return $false }
    return $false
}

# ── Package-manager detection ───────────────────────────────
$HasWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)
$HasChoco  = [bool](Get-Command choco  -ErrorAction SilentlyContinue)
$HasScoop  = [bool](Get-Command scoop  -ErrorAction SilentlyContinue)

# ── Per-user bin folder for portable binaries + shortcuts ───
$AwHome = Join-Path $env:USERPROFILE '.aw'
$AwBin  = Join-Path $AwHome 'bin'
New-Item -ItemType Directory -Force -Path $AwBin | Out-Null

function Ensure-PathContains($folder) {
    if (-not (Test-Path $folder)) { return }
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $userPath) { $userPath = '' }
    $segments = $userPath -split ';' | Where-Object { $_ -ne '' }
    if ($segments -notcontains $folder) {
        $newPath = ($segments + $folder) -join ';'
        [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
        $env:Path = "$env:Path;$folder"
        Write-Info "Added $folder to user PATH"
    }
    if (($env:Path -split ';') -notcontains $folder) {
        $env:Path = "$env:Path;$folder"
    }
}
Ensure-PathContains $AwBin

# ── Strategy: winget ────────────────────────────────────────
function Install-Via-Winget($id) {
    if (-not $HasWinget) { return $false }
    Write-Info "winget install $id"
    & winget install --id $id --silent --accept-source-agreements --accept-package-agreements --scope user 2>&1 |
        Tee-Object -Variable _ | Out-Null
    return $true
}

# ── Strategy: choco ─────────────────────────────────────────
function Install-Via-Choco($pkg) {
    if (-not $HasChoco) { return $false }
    Write-Info "choco install $pkg"
    & choco install $pkg -y --no-progress 2>&1 | Out-Null
    return $true
}

# ── Strategy: scoop ─────────────────────────────────────────
function Install-Via-Scoop($pkg) {
    if (-not $HasScoop) { return $false }
    Write-Info "scoop install $pkg"
    & scoop install $pkg 2>&1 | Out-Null
    return $true
}

# ── Strategy: direct binary download ────────────────────────
function Install-Direct-YtDlp {
    $dst = Join-Path $AwBin 'yt-dlp.exe'
    Write-Info "downloading yt-dlp.exe → $dst"
    try {
        Invoke-WebRequest -UseBasicParsing `
            -Uri 'https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe' `
            -OutFile $dst
        return (Test-Path $dst)
    } catch { Write-Warn2 "yt-dlp.exe download failed: $($_.Exception.Message)"; return $false }
}

function Install-Direct-Ffmpeg {
    $tmpZip = Join-Path $env:TEMP "aw-ffmpeg-$(Get-Date -Format 'yyyyMMddHHmmss').zip"
    $url = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
    Write-Info "downloading ffmpeg → $tmpZip"
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmpZip
        $extract = Join-Path $env:TEMP "aw-ffmpeg-$(Get-Random)"
        Expand-Archive -LiteralPath $tmpZip -DestinationPath $extract -Force
        $exe = Get-ChildItem -Path $extract -Recurse -Filter 'ffmpeg.exe' -File | Select-Object -First 1
        if (-not $exe) { return $false }
        Copy-Item $exe.FullName -Destination (Join-Path $AwBin 'ffmpeg.exe') -Force
        $ffprobe = Get-ChildItem -Path $extract -Recurse -Filter 'ffprobe.exe' -File | Select-Object -First 1
        if ($ffprobe) { Copy-Item $ffprobe.FullName -Destination (Join-Path $AwBin 'ffprobe.exe') -Force }
        Remove-Item -Recurse -Force $extract -ErrorAction SilentlyContinue
        Remove-Item -Force $tmpZip -ErrorAction SilentlyContinue
        return $true
    } catch { Write-Warn2 "ffmpeg download failed: $($_.Exception.Message)"; return $false }
}

# ── Strategy: pip ───────────────────────────────────────────
function Install-Via-Pip($name) {
    if (-not (Test-Tool 'pip')) { return $false }
    Write-Info "pip install --upgrade $name"
    & python -m pip install --upgrade --quiet $name 2>&1 | Out-Null
    return $true
}

# ── Composite installer ─────────────────────────────────────
function Install-Tool($name) {
    if (Test-Tool $name) { Write-Ok "$name already OK"; return $true }
    Write-Step "Installing $name"

    switch ($name) {
        'python' {
            if (Install-Via-Winget 'Python.Python.3.12') {} elseif (Install-Via-Choco 'python') {} elseif (Install-Via-Scoop 'python') {}
        }
        'git' {
            if (Install-Via-Winget 'Git.Git') {} elseif (Install-Via-Choco 'git') {} elseif (Install-Via-Scoop 'git') {}
        }
        'curl' {
            if (Install-Via-Winget 'cURL.cURL') {} elseif (Install-Via-Choco 'curl') {} elseif (Install-Via-Scoop 'curl') {}
        }
        'yt-dlp' {
            if (-not (Install-Via-Winget 'yt-dlp.yt-dlp')) {
                if (-not (Install-Via-Choco 'yt-dlp')) {
                    if (-not (Install-Via-Scoop 'yt-dlp')) {
                        Install-Via-Pip 'yt-dlp' | Out-Null
                    }
                }
            }
            if (-not (Test-Tool 'yt-dlp')) { Install-Direct-YtDlp | Out-Null }
        }
        'ffmpeg' {
            if (-not (Install-Via-Winget 'Gyan.FFmpeg')) {
                if (-not (Install-Via-Choco 'ffmpeg')) {
                    if (-not (Install-Via-Scoop 'ffmpeg')) {
                        Install-Direct-Ffmpeg | Out-Null
                    }
                }
            }
        }
        'flask'    { Install-Via-Pip 'flask' | Out-Null }
        'requests' { Install-Via-Pip 'requests' | Out-Null }
        default {
            if (-not (Install-Via-Winget $name)) {
                if (-not (Install-Via-Choco $name)) {
                    Install-Via-Scoop $name | Out-Null
                }
            }
        }
    }

    # Refresh PATH so newly installed tools are detectable
    $machinePath = [Environment]::GetEnvironmentVariable('Path','Machine')
    $userPath    = [Environment]::GetEnvironmentVariable('Path','User')
    $env:Path    = ($machinePath, $userPath, $env:Path) -join ';'
    Ensure-PathContains $AwBin

    if (Test-Tool $name) { Write-Ok "$name installed"; return $true }
    Write-Err "Could not install $name automatically"
    return $false
}

# ── Run ─────────────────────────────────────────────────────
Show-Banner
Write-Host "  Starting installation..." -ForegroundColor White

$tools = @('python','pip','curl','git','yt-dlp','ffmpeg','flask','requests')
$missing = @()
foreach ($t in $tools) {
    if (-not (Install-Tool $t)) { $missing += $t }
}

# Verify
Write-Step 'Verification'
foreach ($t in $tools) {
    if (Test-Tool $t) { Write-Ok $t } else { Write-Err $t }
}

# ── Default download root + .config ─────────────────────────
$DefaultRoot = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Downloads\AW-DL'
New-Item -ItemType Directory -Force -Path $DefaultRoot | Out-Null

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
@(
    "DOWNLOAD_ROOT=`"$($DefaultRoot -replace '\\','/')`"",
    "AW_PLATFORM=`"windows`""
) | Set-Content -Path (Join-Path $ScriptDir '.config') -Encoding UTF8
Write-Ok "Config saved → $DefaultRoot"

# ── Windows shortcuts (.cmd) ────────────────────────────────
Write-Step 'Creating shortcuts'
$awdlCmd = Join-Path $AwBin 'awdl.cmd'
$awdlWebCmd = Join-Path $AwBin 'awdl-web.cmd'

@"
@echo off
cd /d "$ScriptDir"
python -m webui.server %*
"@ | Set-Content -Encoding ASCII -Path $awdlWebCmd

@"
@echo off
cd /d "$ScriptDir"
echo TUI is Bash-only. Use the Web UI: awdl-web
echo Or run inside WSL/Git-Bash: bash ytdl.sh
"@ | Set-Content -Encoding ASCII -Path $awdlCmd

Write-Ok "Created $awdlWebCmd"
Write-Ok "Created $awdlCmd  (note: full TUI requires WSL or Git-Bash)"

# ── Done ────────────────────────────────────────────────────
Write-Host ""
Write-Host "  ╔══════════════════════════════════════════════════════╗" -ForegroundColor Green
Write-Host "  ║   ✔  Installation complete!                         ║" -ForegroundColor Green
Write-Host "  ╠══════════════════════════════════════════════════════╣" -ForegroundColor Green
Write-Host "  ║   Web UI :  awdl-web   or   .\web.ps1                ║" -ForegroundColor Green
Write-Host "  ║   URL    :  http://127.0.0.1:8765                    ║" -ForegroundColor Green
Write-Host "  ║   Bash   :  install via WSL/Git-Bash for TUI         ║" -ForegroundColor Green
Write-Host "  ╚══════════════════════════════════════════════════════╝" -ForegroundColor Green

if ($missing.Count -gt 0) {
    Write-Warn2 "These tools could not be installed: $($missing -join ', ')"
    Write-Warn2 "Open Web UI → System → Doctor to retry, or re-run install.ps1."
}

if (-not $NoLaunch -and $Host.Name -eq 'ConsoleHost') {
    Write-Host ""
    $ans = Read-Host "Launch Web UI now? [Y/n]"
    if ($ans -notmatch '^[nN]') {
        & (Join-Path $ScriptDir 'web.ps1')
    }
}
