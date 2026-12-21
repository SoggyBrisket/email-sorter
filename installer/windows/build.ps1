<#
Builds EmailSorter-Setup-<version>.exe on Windows.

  powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1

Needs: Windows, internet (downloads Python and packages), Inno Setup 6 (https://jrsoftware.org/isdl.php or: choco install innosetup).
The setup brings its own Python (the python.org "embeddable" build) with every package already inside, so the person who
installs it needs nothing else. Output: dist\EmailSorter-Setup-<version>.exe
#>
param(
  [ValidateSet("standard", "test")][string]$Edition = "standard",   # test = also contains the test lab (fake Betterbird, demo data); see app\test_files.txt
  [string]$PythonVersion = "3.12.10",
  [string]$Dist = "dist"
)
$ErrorActionPreference = "Stop"
$root  = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$stage = Join-Path $root "build\stage"
$dist  = Join-Path $root $Dist
$src   = Join-Path $root "app"                       # the program folder; its contents become the install folder
$ver   = (Get-Content (Join-Path $src "VERSION") -Raw).Trim()
$tag   = ($PythonVersion -split "\.")[0..1] -join ""          # 3.12.10 -> 312
$pyMinor = ($PythonVersion -split "\.")[0..1] -join "."       # 3.12

Write-Host "== Email Sorter $ver ($Edition edition): staging the app"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage | Out-Null
# Copy the app without dev folders, runtime data or other people's files.
robocopy $src $stage /E /NFL /NDL /NJH /NJS /NP `
  /XD .venv python data output backups __pycache__ `
  /XF *.pyc *.zip *.xpi *.exe | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE)" }
$global:LASTEXITCODE = 0
if ($Edition -eq "standard") {   # the standard edition leaves out the files listed in app\test_files.txt
  foreach ($line in Get-Content (Join-Path $src "test_files.txt")) {
    $rel = $line.Trim()
    if ($rel -and -not $rel.StartsWith("#")) { Remove-Item (Join-Path $stage $rel) -Force -ErrorAction SilentlyContinue }
  }
  Remove-Item (Join-Path $stage "test_files.txt") -Force -ErrorAction SilentlyContinue
}
Copy-Item (Join-Path $root "LICENSE") (Join-Path $stage "LICENSE")   # shown on the license page of the setup
New-Item -ItemType Directory -Force -Path (Join-Path $stage "data") | Out-Null
Set-Content -Path (Join-Path $stage "data\.installed") -Value "1"
# Fresh config: only the built-in files; your own rules start empty.
Get-ChildItem (Join-Path $stage "config") -File | Where-Object { $_.Name -match '\.(bak|enc|new)$' -or $_.Name -in @('settings.json','vault.json','.shipped.json') -or $_.Name -like 'replies_user.json*' } | Remove-Item -Force
Set-Content -Path (Join-Path $stage "config\rules_user.json") -Value '{"_help": "Your rules. They run first and override everything else. Edit in the app or here.", "rules": []}'

Write-Host "== Python $PythonVersion (embeddable)"
$zip = Join-Path $env:TEMP "python-$PythonVersion-embed-amd64.zip"
if (-not (Test-Path $zip)) {
  Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $zip
}
$py = Join-Path $stage "python"
Expand-Archive $zip -DestinationPath $py -Force
# The embeddable build ignores PYTHONPATH and the script folder, so list the paths in its ._pth file.
# ".." is the app folder (server.py and the other modules live there).
$pth = Join-Path $py "python$tag._pth"
Set-Content -Path $pth -Value @("python$tag.zip", ".", "..", "Lib\site-packages", "import site") -Encoding ASCII

Write-Host "== Packages"
$site = Join-Path $py "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $site | Out-Null
$pipArgs = @("--disable-pip-version-check", "--upgrade", "--target", $site, "-r", (Join-Path $src "requirements.txt"), "-r", (Join-Path $src "requirements-window.txt"))
$hostMinor = (python -c "import sys; print('%d.%d' % sys.version_info[:2])").Trim()
if ($hostMinor -eq $pyMinor) {
  # Same Python version as the bundled one: a normal install. (pywebview needs proxy_tools, which is source-only on PyPI, so
  # "wheels only" would fail; it is pure Python and builds fine here.)
  python -m pip install @pipArgs
} else {
  Write-Host "Python on this PC is ${hostMinor}, the bundled one is ${pyMinor}: installing Windows wheels only (use Python ${pyMinor} to avoid this)"
  python -m pip install @pipArgs --only-binary=:all: --platform win_amd64 --python-version $pyMinor --implementation cp
}
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "== Smoke test with the bundled Python"
$bundled = Join-Path $py "python.exe"
& $bundled -c "import sqlite3, ssl, ctypes, cryptography, webview; print('imports ok, sqlite', sqlite3.sqlite_version)"
if ($LASTEXITCODE -ne 0) { throw "the bundled Python cannot import its packages" }
# the launcher modules must import on the embeddable Python too (it has no venv module)
Push-Location $stage
try { & $bundled -c "import start, appctl, shortcut, updater, server; print('launcher modules ok')" } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw "the app cannot start on the bundled Python" }
Push-Location $stage
try {
  & $bundled "tests\run_cases.py"
  if ($LASTEXITCODE -ne 0) { throw "rule tests failed" }
  # The add-on file, built by the app's own packer so it is identical to the one Settings > Betterbird offers.
  & $bundled -c "import server, pathlib; pathlib.Path('betterbird_addon/email-sorter-betterbird.xpi').write_bytes(server.addon_package())"
  if ($LASTEXITCODE -ne 0) { throw "could not build the Betterbird add-on file" }
} finally { Pop-Location }
Get-ChildItem $stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Remove-Item (Join-Path $stage "data\*") -Recurse -Force -Exclude ".installed" -ErrorAction SilentlyContinue

Write-Host "== Inno Setup"
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
  foreach ($c in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
    if (Test-Path $c) { $iscc = $c; break }
  }
}
if (-not $iscc) { throw "Inno Setup 6 not found. Install it (choco install innosetup) and run this again." }
New-Item -ItemType Directory -Force -Path $dist | Out-Null
& $iscc "/DAppVersion=$ver" "/DSourceDir=$stage" "/DOutputDir=$dist" "/DEdition=$Edition" (Join-Path $PSScriptRoot "EmailSorter.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
$pattern = if ($Edition -eq "test") { "EmailSorter-Setup-*-Test.exe" } else { "EmailSorter-Setup-$ver.exe" }
Write-Host "== Done: $(Get-ChildItem $dist -Filter $pattern | Select-Object -First 1 -ExpandProperty FullName)"
