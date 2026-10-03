$ErrorActionPreference = 'Stop'
$pythonCommand = if ($env:SUMATRA_TRANSLATOR_PYTHON) { $env:SUMATRA_TRANSLATOR_PYTHON } else { 'python' }
Push-Location $PSScriptRoot
try {
    & $pythonCommand -m unittest discover -v
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }
    & $pythonCommand -m PyInstaller --noconfirm --onefile --windowed --noupx --name SumatraDeepSeekTranslator-Setup --distpath dist --workpath build --specpath build app.py
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
} finally {
    Pop-Location
}
