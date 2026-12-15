$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = '.\.venv\Scripts\python.exe'
$version = & $python -c "from radio import VERSION; print(VERSION)"
if ($LASTEXITCODE -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid version' }
# A Conda-based Python keeps the DLLs of ctypes, bz2 and lzma outside its DLLs folder.
$libraries = Join-Path (& $python -c "import sys; print(sys.base_prefix)") 'Library\bin'
if (Test-Path -LiteralPath $libraries) { $env:PATH = "$libraries;$env:PATH" }
$root = Join-Path 'dist' $version
# Never let PyInstaller clean a directory that may contain a running application.
if (Test-Path -LiteralPath $root) {
    $root = Join-Path 'dist' "$version-$(Get-Date -Format 'yyyyMMdd-HHmmssfff')"
}
New-Item -ItemType Directory -Path $root | Out-Null
$app = Join-Path $root 'TrackRadioVersion'
New-Item -ItemType Directory -Force build | Out-Null
& $python -c "from radio.gui import QApplication, logo; app=QApplication([]); assert logo().save('build/icon.ico')"
if ($LASTEXITCODE) { throw 'Icon generation failed' }
& $python -m PyInstaller --distpath $root --log-level WARN TrackRadioVersion.spec
if ($LASTEXITCODE) { throw 'Build failed' }
Copy-Item README.md, AGENTS.md, CLAUDE.md, LICENSE, THIRD_PARTY.md -Destination $app
$docs = New-Item -ItemType Directory -Path (Join-Path $app 'docs')
Copy-Item docs\analysis.md -Destination $docs.FullName
& $python -c "import shutil,sys; root=sys.argv[1]; shutil.make_archive(root+'/TrackRadioVersion-Windows-x64','zip',root,'TrackRadioVersion')" $root
if ($LASTEXITCODE) { throw 'Packaging failed' }
Get-FileHash -LiteralPath (Join-Path $root 'TrackRadioVersion-Windows-x64.zip')
