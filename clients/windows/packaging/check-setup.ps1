<#
.SYNOPSIS
  Install Ocean with the built setup .exe, check what a user sees, then remove it.

.DESCRIPTION
  For a throwaway Windows machine (the msi CI job), run as administrator,
  after check-msi.ps1 has removed its own install. It runs the setup
  silently and checks:
  - Apps and features shows one Ocean entry (the setup's; the MSI's own
    entry is hidden), with its version;
  - the installed files and the Start menu entry are there, and the installed
    brain imports and has the model picker (freefall model);
  - removing it with the setup takes away the entry, the Start menu entry
    and the folder.
  Both logs are written next to the setup.

.EXAMPLE
  pwsh clients/windows/packaging/check-setup.ps1 -Setup clients/windows/packaging/out/Ocean-0.3.0-x64-setup.exe
#>
param(
  [Parameter(Mandatory = $true)] [string] $Setup,
  # Default: the version in the file name build-msi.ps1 gives it.
  [string] $Version = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Setup = (Resolve-Path -LiteralPath $Setup).Path
if (-not $Version) {
  if ((Split-Path -Leaf $Setup) -notmatch '^Ocean-(\d+\.\d+\.\d+)-x64-setup\.exe$') { throw "pass -Version: no version in the file name $Setup" }
  $Version = $Matches[1]
}
$Logs = Split-Path -Parent $Setup
$InstallDir = Join-Path $env:ProgramFiles "Ocean"
$Shortcut = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\Ocean.lnk"
$UninstallKeys = @(
  "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
  "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*"
)

# Every Ocean entry, and the ones Apps and features shows (an MSI inside a
# setup is registered with SystemComponent = 1, which hides it).
function Get-AllEntries {
  @(Get-ItemProperty -Path $UninstallKeys -ErrorAction SilentlyContinue |
    Where-Object { $_.PSObject.Properties["DisplayName"] -and $_.DisplayName -ceq "Ocean" })
}
function Get-ShownEntries {
  @(Get-AllEntries | Where-Object { -not ($_.PSObject.Properties["SystemComponent"] -and $_.SystemComponent -eq 1) })
}

function Invoke-Setup([string[]] $Arguments) {
  $p = Start-Process -FilePath $Setup -ArgumentList $Arguments -Wait -PassThru
  # 3010: done, a restart is needed to finish; 1641: done, a restart was started.
  if ($p.ExitCode -notin @(0, 3010, 1641)) { throw "setup $($Arguments -join ' ') exited with $($p.ExitCode)" }
}

if (Get-AllEntries) { throw "Ocean is already installed on this machine; this check needs a clean one" }

Write-Host "install with the setup"
Invoke-Setup @("/install", "/quiet", "/norestart", "/log", "`"$(Join-Path $Logs 'setup-install.log')`"")

$Shown = @(Get-ShownEntries)
if ($Shown.Count -ne 1) { throw "Apps and features: expected one Ocean entry, found $($Shown.Count)" }
$Entry = $Shown[0]
if (-not "$($Entry.DisplayVersion)".StartsWith($Version)) { throw "Apps and features: version $($Entry.DisplayVersion), expected $Version" }
Write-Host "Apps and features: $($Entry.DisplayName) $($Entry.DisplayVersion)"

foreach ($f in @("freefall.cmd", "freefall-brain.cmd", "bin\freefall-brain.cmd", "bin\freefall-windows.exe", "brain\python\python.exe", "LICENSE.txt")) {
  if (-not (Test-Path -LiteralPath (Join-Path $InstallDir $f))) { throw "not installed: $f" }
}
if (-not (Test-Path -LiteralPath $Shortcut)) { throw "no Start menu entry at $Shortcut" }
$Link = (New-Object -ComObject WScript.Shell).CreateShortcut($Shortcut)
if ((Split-Path -Leaf $Link.TargetPath) -ne "cmd.exe") { throw "the Start menu entry runs $($Link.TargetPath), not cmd.exe" }
if (-not $Link.Arguments.Contains((Join-Path $InstallDir "freefall.cmd"))) { throw "the Start menu entry does not run freefall.cmd: $($Link.Arguments)" }
Write-Host "Start menu entry: $($Link.TargetPath) $($Link.Arguments)"

# The installed brain has the model picker. The list needs no network: with
# no key and no Ollama it still names the demo model and what is missing.
$Python = Join-Path $InstallDir "brain\python\python.exe"
$Data = Join-Path $Logs "check-setup-data"
$OldData = $env:FREEFALL_DATA_DIR
$env:FREEFALL_DATA_DIR = $Data
try {
  $List = & $Python -I -B -m freefall.cli model list
  if ($LASTEXITCODE -ne 0) { throw "the installed brain has no model picker (freefall model list exited $LASTEXITCODE)" }
  if (-not ($List -match "fake:demo")) { throw "freefall model list did not list the demo model: $List" }
  & $Python -I -B -m freefall.cli model set fake:demo
  if ($LASTEXITCODE -ne 0) { throw "freefall model set fake:demo exited $LASTEXITCODE" }
  $Now = & $Python -I -B -m freefall.cli model show
  if ("$Now".Trim() -ne "fake:demo") { throw "freefall model show says '$Now' after picking fake:demo" }
  Write-Host "model picker: picked and read back fake:demo"
} finally {
  $env:FREEFALL_DATA_DIR = $OldData
  Remove-Item -Recurse -Force -LiteralPath $Data -ErrorAction SilentlyContinue
}

# The API key settings: a made-up key goes into Windows Credential Manager
# through the installed brain, shows as saved (never as its value), and is
# removed again. This is the only place the real store is exercised.
$Dummy = "check-setup-not-a-real-key-0123456789"
"$Dummy" | & $Python -I -B -m freefall.cli keys set deepseek
if ($LASTEXITCODE -ne 0) { throw "freefall keys set deepseek exited $LASTEXITCODE" }
try {
  $Keys = (& $Python -I -B -m freefall.cli keys list) -join "`n"
  if ($LASTEXITCODE -ne 0) { throw "freefall keys list exited $LASTEXITCODE" }
  if (-not ($Keys -match "DeepSeek\s+saved")) { throw "freefall keys list does not show the saved key: $Keys" }
  if ($Keys.Contains($Dummy)) { throw "freefall keys list printed the key" }
  $Read = & $Python -I -B -c "from freefall import winkeys; print(winkeys.store().read('DEEPSEEK_API_KEY') == '$Dummy')"
  if ("$Read".Trim() -ne "True") { throw "the key read back from Credential Manager is not the one saved" }
} finally {
  & $Python -I -B -m freefall.cli keys delete deepseek
}
if ($LASTEXITCODE -ne 0) { throw "freefall keys delete deepseek exited $LASTEXITCODE" }
$Keys = (& $Python -I -B -m freefall.cli keys list) -join "`n"
if ($Keys -match "DeepSeek\s+saved") { throw "the key is still saved after freefall keys delete" }
Write-Host "API key settings: saved, listed and removed a key in Credential Manager"

# On-device speech: the installed brain carries the speech runtime, it loads,
# and the speech screen lists the models (nothing is downloaded here).
$Speech = (& $Python -I -B -m freefall.cli speech-model status) -join "`n"
if ($LASTEXITCODE -ne 0) { throw "freefall speech-model status exited $LASTEXITCODE" }
if ($Speech -match "needs-runtime|unavailable") { throw "the installed brain has no speech runtime: $Speech" }
if (-not ($Speech -match "whisper:ivrit-turbo missing")) { throw "freefall speech-model status does not list whisper:ivrit-turbo: $Speech" }
$Screen = ("" | & $Python -I -B -m freefall.cli speech) -join "`n"
if ($LASTEXITCODE -ne 0) { throw "freefall speech exited $LASTEXITCODE`: $Screen" }
if (-not ($Screen -match "whisper:ivrit-turbo\s+\d+ MB download")) { throw "the speech screen does not offer whisper:ivrit-turbo: $Screen" }
Write-Host "speech: the runtime loads and the speech screen lists the models"

# The Ocean window: served by the installed Python to this computer only.
# It must hand out the page for its token, refuse a request without it, and
# list the models. Edge is not opened here (--no-open prints the address).
$Client = Join-Path $InstallDir "bin\freefall-windows.exe"
$WinOut = Join-Path $env:TEMP "ocean-window-check.txt"
$WinErr = Join-Path $env:TEMP "ocean-window-check-err.txt"
Remove-Item $WinOut, $WinErr -ErrorAction SilentlyContinue
$WinArgs = @("-I", "-B", "-u", "-m", "freefall.cli", "window", "--client", "`"$Client`"", "--no-open")
$Win = Start-Process -FilePath $Python -ArgumentList $WinArgs -PassThru -WindowStyle Hidden -RedirectStandardOutput $WinOut -RedirectStandardError $WinErr
try {
    $Url = $null
    foreach ($i in 1..60) {
        Start-Sleep -Milliseconds 500
        $Found = Select-String -Path $WinOut -Pattern "http://127\.0\.0\.1:\d+/\?t=\S+" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($Found) { $Url = $Found.Matches[0].Value; break }
        if ($Win.HasExited) { break }
    }
    if (-not $Url) { throw "freefall window printed no address: $(Get-Content $WinOut, $WinErr -ErrorAction SilentlyContinue)" }
    $Base, $Token = $Url -split "\?t="
    $Page = Invoke-WebRequest -UseBasicParsing -Uri $Url
    if (-not ($Page.Content -match "<title>Ocean</title>")) { throw "the Ocean window did not serve its page" }
    $Models = Invoke-RestMethod -Uri ($Base + "api/models") -Headers @{ "X-Ocean-Token" = $Token }
    if (-not $Models.current) { throw "the Ocean window lists no current model" }
    $Refused = $false
    try { Invoke-WebRequest -UseBasicParsing -Uri ($Base + "api/models") | Out-Null } catch { $Refused = $true }
    if (-not $Refused) { throw "the Ocean window answered a request without its token" }
    Write-Host "Ocean window: serves its page, lists the models (current: $($Models.current)), refuses a request without the token"
} finally {
    if (-not $Win.HasExited) { Stop-Process -Id $Win.Id -Force }
}

Write-Host "uninstall with the setup"
Invoke-Setup @("/uninstall", "/quiet", "/norestart", "/log", "`"$(Join-Path $Logs 'setup-uninstall.log')`"")
if (Get-AllEntries) { throw "Ocean is still registered after the setup removed it" }
if (Test-Path -LiteralPath $Shortcut) { throw "the Start menu entry is still there after uninstall" }
if (Test-Path -LiteralPath $InstallDir) { throw "$InstallDir is still there after uninstall" }
Write-Host "setup check: PASS"
