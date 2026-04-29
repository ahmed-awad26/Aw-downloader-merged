#requires -Version 5.1
<#
═══════════════════════════════════════════════════════════════
  AW Downloader  ·  Web UI launcher  (Windows)
  Auto-installs missing dependencies on first run.
═══════════════════════════════════════════════════════════════
#>

[CmdletBinding()]
param(
    [string]$BindHost = '127.0.0.1',
    [int]$Port = 8765,
    [switch]$Public,
    [switch]$Debug,
    [switch]$SkipBootstrap
)

$ErrorActionPreference = 'Stop'

if ($Public) { $BindHost = '0.0.0.0' }

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

# Ensure %USERPROFILE%\.aw\bin is on PATH (where install.ps1 puts portable binaries)
$AwBin = Join-Path $env:USERPROFILE '.aw\bin'
if ((Test-Path $AwBin) -and (($env:Path -split ';') -notcontains $AwBin)) {
    $env:Path = "$AwBin;$env:Path"
}

function Test-Tool($name) {
    switch ($name) {
        'python' { (& python --version) 2>$null; return ($LASTEXITCODE -eq 0) }
        'flask'  { (& python -c 'import flask') 2>$null; return ($LASTEXITCODE -eq 0) }
        default  { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }
    }
}

if (-not $SkipBootstrap) {
    if (-not (Test-Tool 'python')) {
        Write-Host "python is missing — running install.ps1 once…" -ForegroundColor Yellow
        & (Join-Path $ScriptDir 'install.ps1') -NoLaunch
    }
    foreach ($t in @('flask','yt-dlp','ffmpeg')) {
        if (-not (Test-Tool $t)) {
            Write-Host "$t is missing — running install.ps1 to repair…" -ForegroundColor Yellow
            & (Join-Path $ScriptDir 'install.ps1') -NoLaunch
            break
        }
    }
}

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "python not found. Please install Python 3 (winget install Python.Python.3.12) and re-run." -ForegroundColor Red
    exit 127
}

Write-Host ""
Write-Host "  ╔══════════════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host ("  ║   AW Downloader · Web UI                            ║") -ForegroundColor Cyan
Write-Host ("  ║   listening on http://{0}:{1}" -f $BindHost, $Port)        -ForegroundColor Cyan
Write-Host ("  ║   Stop with Ctrl-C")                                       -ForegroundColor Cyan
Write-Host "  ╚══════════════════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

$env:AWDL_WEB_HOST = $BindHost
$env:AWDL_WEB_PORT = "$Port"
if ($Debug) { $env:AWDL_WEB_DEBUG = '1' }

$args = @('-m','webui.server','--host',$BindHost,'--port',"$Port")
if ($Debug) { $args += '--debug' }

& python @args
