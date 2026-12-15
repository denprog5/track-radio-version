$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = '.\.venv\Scripts\python.exe'
New-Item -ItemType Directory -Force build | Out-Null
& $python -c "from radio.gui import QApplication, logo; app=QApplication([]); assert logo().save('build/icon.ico')"
if ($LASTEXITCODE) { throw 'Icon generation failed' }
& $python -m PyInstaller --noconfirm --log-level WARN TrackRadioVersion.spec
if ($LASTEXITCODE) { throw 'Build failed' }
Copy-Item README.md, AGENTS.md, CLAUDE.md, LICENSE, THIRD_PARTY.md -Destination dist\TrackRadioVersion
New-Item -ItemType Directory -Force dist\TrackRadioVersion\docs | Out-Null
Copy-Item docs\analysis.md -Destination dist\TrackRadioVersion\docs
& $python -c "import shutil; shutil.make_archive('dist/TrackRadioVersion-Windows-x64','zip','dist','TrackRadioVersion')"
if ($LASTEXITCODE) { throw 'Packaging failed' }
Get-FileHash dist\TrackRadioVersion-Windows-x64.zip
