<#
Builds EmailSorter-Setup-<version>.exe on Windows.

  powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1

Needs: Windows, internet (downloads Python and packages), Inno Setup 6 (https://jrsoftware.org/isdl.php or: choco install innosetup).
The setup brings its own Python (the python.org "embeddable" build) with every package already inside, so the person who
installs it needs nothing else. Output: dist\EmailSorter-Setup-<version>.exe
#>
param(
  [ValidateSet("standard", "test")][string]$Edition = "standard",   # test = also contains the test lab (fake Betterbird, demo data); see app\test_files.txt
  # The python.org "embeddable" build. Its files are signed by the Python Software Foundation (checked below); the checksum pins this exact zip.
  # To move to a newer one, change both values: Get-FileHash python-<version>-embed-amd64.zip
  [string]$PythonVersion = "3.14.11",
  [string]$PythonSha256 = "52B9775FE08EB7344068FB2EA161482CD78FDCCBBE921603271CD60AAAEC5964",
  [string]$Dist = "dist"
)
$ErrorActionPreference = "Stop"
$root  = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$stage = Join-Path $root "build\stage"
$dist  = Join-Path $root $Dist
$src   = Join-Path $root "app"                       # the program folder; its contents become the install folder
$ver   = (Get-Content (Join-Path $src "VERSION") -Raw).Trim()
$tag   = ($PythonVersion -split "\.")[0..1] -join ""          # 3.14.11 -> 314
$pyMinor = ($PythonVersion -split "\.")[0..1] -join "."       # 3.14
$lock  = Join-Path $PSScriptRoot "requirements.lock"          # every package with its exact version and checksums
$tools = Join-Path $PSScriptRoot "build-tools.lock"           # what builds the one package that comes as source (proxy_tools)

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
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $PythonSha256) {
  Remove-Item $zip -Force
  throw "The Python download does not have the expected checksum, so it was not used."
}
$py = Join-Path $stage "python"
Expand-Archive $zip -DestinationPath $py -Force
Get-ChildItem $py -Recurse -Include *.exe, *.dll, *.pyd | ForEach-Object {
  if ((Get-AuthenticodeSignature $_.FullName).Status -ne "Valid") { throw "$($_.Name) from python.org has no valid signature." }
}
# The embeddable build ignores PYTHONPATH and the script folder, so list the paths in its ._pth file.
# ".." is the app folder (server.py and the other modules live there).
$pth = Join-Path $py "python$tag._pth"
Set-Content -Path $pth -Value @("python$tag.zip", ".", "..", "Lib\site-packages", "import site") -Encoding ASCII

Write-Host "== Packages"
$site = Join-Path $py "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $site | Out-Null
$pipArgs = @("--disable-pip-version-check", "--no-deps", "--require-hashes", "--target", $site, "-r", $lock)
$hostMinor = (python -c "import sys; print('%d.%d' % sys.version_info[:2])").Trim()
if ($hostMinor -eq $pyMinor) {
  # Same Python version as the bundled one: a normal install. (pywebview needs proxy_tools, which is source-only on PyPI, so
  # "wheels only" would fail; it is pure Python and builds fine here, with build tools that are pinned as well.)
  python -m pip install --disable-pip-version-check --require-hashes -r $tools
  if ($LASTEXITCODE -ne 0) { throw "pip install of the build tools failed" }
  python -m pip install @pipArgs --no-build-isolation
} else {
  Write-Host "Python on this PC is ${hostMinor}, the bundled one is ${pyMinor}: installing Windows wheels only (use Python ${pyMinor} to avoid this)"
  python -m pip install @pipArgs --only-binary=:all: --platform win_amd64 --python-version $pyMinor --implementation cp
}
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
$bin = Join-Path $site "bin"   # command-line starters of the packages: the app never uses them
if (Test-Path $bin) { Remove-Item $bin -Recurse -Force }
python (Join-Path $root "scripts\pe_check.py") $stage
if ($LASTEXITCODE -ne 0) { throw "a program file was built without the usual memory protections" }

Write-Host "== Smoke test with the bundled Python"
$bundled = Join-Path $py "python.exe"
& $bundled -c "import sqlite3, ssl, ctypes, cryptography, webview; print('imports ok, sqlite', sqlite3.sqlite_version)"
if ($LASTEXITCODE -ne 0) { throw "the bundled Python cannot import its packages" }
# the launcher modules must import on the embeddable Python too (it has no venv module)
Push-Location $stage
try { & $bundled healthcheck.py $ver } finally { Pop-Location }   # the same check the installer runs after copying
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
