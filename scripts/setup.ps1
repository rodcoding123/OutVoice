#Requires -Version 5.1
[CmdletBinding()]
param(
    [string] $Python,
    [switch] $RegisterCodex
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$interpreter = Join-Path $venv 'Scripts\python.exe'
$check = "import sys, sysconfig; sys.exit(0 if sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 11) and sysconfig.get_platform() == 'win-amd64' else 1)"

if (-not (Test-Path -LiteralPath $interpreter -PathType Leaf)) {
    $launcher = $Python
    $prefix = @()
    if (-not $launcher) {
        $command = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($command) {
            & $command.Source -c $check
            if ($LASTEXITCODE -eq 0) { $launcher = $command.Source }
        }
        if (-not $launcher) {
            $command = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if (-not $command) { throw 'Install 64-bit CPython 3.11 or supply its path with -Python.' }
            $launcher = $command.Source
            $prefix = @('-3.11')
        }
    }
    & $launcher @prefix -c $check
    if ($LASTEXITCODE -ne 0) { throw 'OutVoice requires 64-bit CPython 3.11 for Windows x64.' }
    & $launcher @prefix -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create .venv.' }
}
& $interpreter -c $check
if ($LASTEXITCODE -ne 0) { throw 'The existing .venv needs to use 64-bit CPython 3.11 for Windows x64.' }
& $interpreter -c 'import tkinter'
if ($LASTEXITCODE -ne 0) { throw 'Reinstall Python with Tcl/Tk support for the desktop fallback.' }

& $interpreter -m pip install --disable-pip-version-check --only-binary=:all: --requirement (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
& $interpreter -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Python dependency validation failed.' }
& (Join-Path $PSScriptRoot 'build-host.ps1')

if ($RegisterCodex) {
    $codex = Get-Command codex -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $codex) { throw 'Install Codex CLI and make it available on PATH to register the MCP server.' }
    & $codex.Source mcp add outvoice -- $interpreter -s -X utf8 (Join-Path $root 'app\mcp_server.py')
    if ($LASTEXITCODE -ne 0) { throw 'Codex MCP registration failed.' }
}
