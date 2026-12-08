# VinciEdit setup (started by Setup.cmd). Safe to run again: it only adds what is missing.
#  1. finds Python 3.11-3.13 (offers to install Python 3.12 with winget if there is none)
#  2. makes the python-env folder next to the app and installs the packages from setup\requirements.txt
#  3. installs the VinciEdit_Connections bridge into DaVinci Resolve's Scripts menu (with a new secret token for this PC)
#  4. adds VinciEdit to the Start menu and the Desktop
param([switch]$TestOnly)   # tests: skip the bridge and the shortcuts (they would replace the real ones on this PC)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envDir = Join-Path $root "python-env"
$envPy = Join-Path $envDir "Scripts\python.exe"

function Say($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host ""; Write-Host "SETUP STOPPED: $text" -ForegroundColor Red; exit 1 }

function Test-Python($exe, $pre) {
    try {
        $v = & $exe @pre -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -match '^3\.(11|12|13)$') { return $true }
    } catch {}
    return $false
}

function Find-Python {
    foreach ($ver in "3.12", "3.13", "3.11") {
        if ((Get-Command py -ErrorAction SilentlyContinue) -and (Test-Python "py" @("-$ver"))) { return @("py", "-$ver") }
    }
    foreach ($ver in "312", "313", "311") {
        foreach ($base in "$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles") {
            $exe = Join-Path $base "Python$ver\python.exe"
            if ((Test-Path $exe) -and (Test-Python $exe @())) { return @($exe) }
        }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*" -and (Test-Python $cmd.Source @())) { return @($cmd.Source) }
    return $null
}

Write-Host "VinciEdit setup" -ForegroundColor Green
Write-Host "Folder: $root"

# ---- 1. Python
Say "Looking for Python 3.11 - 3.13"
$py = Find-Python
if (-not $py) {
    Write-Host "Python 3.12 is needed (VinciEdit's tools and DaVinci Resolve's script menu both use it)."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $a = Read-Host "Install Python 3.12 now with winget? (y/n)"
        if ($a -match '^[yY]') {
            winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements
            $py = Find-Python
        }
    }
    if (-not $py) {
        Start-Process "https://www.python.org/downloads/windows/"
        Fail "install Python 3.12 from python.org (tick 'Add python.exe to PATH'), then run Setup.cmd again."
    }
}
$pyExe = $py[0]; $pyArgs = @($py | Select-Object -Skip 1)
Write-Host ("Using: " + ($py -join " "))

# ---- 2. Packages in the app's own folder
if ((Test-Path $envPy) -and -not (Test-Python $envPy @())) {   # e.g. the folder was moved: a python-env only works where it was made
    Say "Remaking the python-env folder"
    Remove-Item -Recurse -Force $envDir
}
if (-not (Test-Path $envPy)) {
    Say "Making the python-env folder"
    & $pyExe @pyArgs -m venv $envDir
    if ($LASTEXITCODE -ne 0) { Fail "could not make the python-env folder." }
}
Say "Installing Python packages (first time: a few minutes, ~300 MB)"
& $envPy -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "installing the packages failed (see the messages above). Check the internet connection and run Setup.cmd again." }

# ---- 3. The bridge inside DaVinci Resolve
if ($TestOnly) { Write-Host "TEST: packages OK, bridge and shortcuts skipped"; exit 0 }
Say "Installing the bridge into DaVinci Resolve"
if (-not (Test-Path "$env:APPDATA\Blackmagic Design\DaVinci Resolve")) {
    Write-Host "DaVinci Resolve doesn't seem to have been started on this PC yet. The bridge is installed anyway;" -ForegroundColor Yellow
    Write-Host "if it isn't in Resolve's menu later, open Resolve once and run Setup.cmd again." -ForegroundColor Yellow
}
& $envPy -I (Join-Path $root "tools\install_bridge.py")
if ($LASTEXITCODE -ne 0) { Fail "installing the bridge failed." }

# ---- 4. Shortcuts
Say "Adding VinciEdit to the Start menu and the Desktop"
$exe = Join-Path $root "app\VinciEdit.exe"
$icon = Join-Path $root "app\resources\app\electron\icon.ico"
Get-ChildItem (Join-Path $root "app"), (Join-Path $root "tools") -Recurse -File | Unblock-File   # downloaded-file mark: no warning when opened
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in [Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop")) {
    $lnk = $shell.CreateShortcut((Join-Path $dir "VinciEdit.lnk"))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = Join-Path $root "app"
    $lnk.IconLocation = $icon
    $lnk.Description = "VinciEdit - AI editing for DaVinci Resolve"
    $lnk.Save()
}

Write-Host ""
Write-Host "Done." -ForegroundColor Green
Write-Host " - Open VinciEdit from the Start menu or the Desktop. The first start asks for your own OpenAI, Anthropic or Google Gemini API key."
Write-Host " - In DaVinci Resolve: Workspace > Scripts > Utility > VinciEdit_Connections (start it each time you open Resolve)."
Write-Host " - If you move this folder, run Setup.cmd again."
