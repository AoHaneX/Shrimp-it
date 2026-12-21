# Build the Shrimp'It MCP deliverables into release\: ShrimpIt-MCP-vX.Y.Z-win64.zip (any stdio client) and
# ShrimpIt-MCP-vX.Y.Z.mcpb (Claude Desktop extension), both started for real over stdio from a folder
# with spaces and accents, with no Python on the PATH (scripts\verify_mcp.py). SHA256SUMS.txt and
# release-notes.md, written by build_windows.ps1, are completed with both files.
# Run it through build_windows.ps1, or alone after a first build_windows.ps1 (it needs release\SHA256SUMS.txt).
param(
    [string]$Python = "",
    [string]$ReleaseDir = "",
    # Use dist\shrimpit-mcp as built by build_windows.ps1 instead of running PyInstaller again.
    [switch]$ReuseBundle
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not $Python) { $Python = $venvPython }
if (-not $ReleaseDir) { $ReleaseDir = Join-Path $projectRoot 'release' }
# Pinned: the extension is validated and packed by the reference CLI of the MCPB format.
$mcpbCli = '@anthropic-ai/mcpb@2.1.2'
$dist = Join-Path $projectRoot 'dist'
$work = Join-Path $projectRoot 'build\pyinstaller-mcp'
$bundle = Join-Path $dist 'shrimpit-mcp'
$stage = Join-Path $projectRoot 'build\mcpb'

function Invoke-Checked([string]$Message, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw $Message }
}

function Expand-Zip([string]$Archive, [string]$Destination) {
    # Python writes and reads '/' separators like every other tool; the folder name has spaces and accents.
    Remove-Item $Destination -Recurse -Force -ErrorAction SilentlyContinue
    Invoke-Checked "Could not extract $Archive." {
        & $Python -c "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" $Archive $Destination
    }
}

Push-Location $projectRoot
try {
    if (-not (Get-Command npx.cmd -ErrorAction SilentlyContinue)) { throw 'Node.js (npx) is required to validate and pack the .mcpb extension.' }
    if (-not (Test-Path $Python)) { throw "Python not found: $Python (run scripts\build_windows.ps1 first or create .venv)." }
    $probe = "import importlib.util as u, sys; sys.exit(any(u.find_spec(n) is None for n in ('mcp', 'PyInstaller', 'ziglang', 'PIL')))"
    & $Python -c $probe
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked 'Could not install the MCP build dependencies.' { & $Python -m pip install -e ".[build,mcp]" }
    }
    $version = (& $Python packaging\mcp_release.py version)
    Write-Host "Shrimp'It MCP $version"
    if (-not (Test-Path (Join-Path $ReleaseDir 'SHA256SUMS.txt'))) { throw "Missing $ReleaseDir\SHA256SUMS.txt: run scripts\build_windows.ps1 first." }

    # Always rebuild the ExoQuant palette engine from the reviewed C sources, as build_windows.ps1 does.
    Invoke-Checked 'Could not compile the ExoQuant palette engine.' { & $Python scripts\build_png_engine.py }
    if (-not ($ReuseBundle -and (Test-Path (Join-Path $bundle 'shrimpit-mcp.exe')))) {
        Invoke-Checked 'PyInstaller build failed.' {
            & $Python -m PyInstaller --noconfirm --clean --log-level WARN --distpath $dist --workpath $work packaging\shrimpit-mcp.spec
        }
    }
    Invoke-Checked 'Could not create the MCP archive.' {
        & $Python packaging\mcp_release.py package --bundle $bundle --release $ReleaseDir --stage $stage
    }
    $zip = Join-Path $ReleaseDir "ShrimpIt-MCP-v$version-win64.zip"
    $extension = Join-Path $ReleaseDir "ShrimpIt-MCP-v$version.mcpb"
    Remove-Item $extension -ErrorAction SilentlyContinue
    Invoke-Checked 'The MCPB manifest is invalid.' { & npx.cmd --yes $mcpbCli validate (Join-Path $stage 'manifest.json') }
    Invoke-Checked 'mcpb pack failed.' { & npx.cmd --yes $mcpbCli pack $stage $extension }

    # Start each artifact as a user gets it: extracted to a folder with spaces and accents, empty PATH.
    $check = Join-Path $env:TEMP "Shrimp'It MCP $([char]0xE9) $PID"
    try {
        Expand-Zip $zip $check
        Invoke-Checked 'The ZIP server failed the stdio checks.' { & $Python scripts\verify_mcp.py --exe (Join-Path $check 'shrimpit-mcp.exe') }
        Expand-Zip $extension $check
        Invoke-Checked 'The .mcpb server failed the stdio checks.' { & $Python scripts\verify_mcp.py --exe (Join-Path $check 'server\shrimpit-mcp.exe') }
    } finally {
        Remove-Item $check -Recurse -Force -ErrorAction SilentlyContinue
    }

    Invoke-Checked 'The MCP files do not follow the release layout.' { & $Python packaging\mcp_release.py finalize --release $ReleaseDir }
    Invoke-Checked 'SHA256SUMS.txt does not match the files.' { & $Python packaging\mcp_release.py verify --release $ReleaseDir }
    Get-ChildItem $ReleaseDir -Filter "ShrimpIt-MCP-v$version*" | ForEach-Object {
        Write-Host ('{0}  {1:N1} Mo' -f $_.Name, ($_.Length / 1MB))
    }
} finally {
    Pop-Location
}
