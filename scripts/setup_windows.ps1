param()

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$PythonCommand = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCommand) {
    throw "Python 3.11 oder neuer wurde nicht gefunden. Installiere Python und aktiviere 'Add Python to PATH'."
}

& $PythonCommand.Source -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Mini-SOC benötigt Python 3.11 oder neuer."
}

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Erstelle lokale virtuelle Python-Umgebung..."
    & $PythonCommand.Source -m venv (Join-Path $ProjectRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Virtuelle Umgebung konnte nicht erstellt werden." }
}

Write-Host "Installiere Projektabhängigkeiten..."
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Abhängigkeitsinstallation fehlgeschlagen." }

$ConfigPath = Join-Path $ProjectRoot "config\windows-sources.yaml"
$ExamplePath = Join-Path $ProjectRoot "config\windows-sources.example.yaml"
if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExamplePath $ConfigPath
    Write-Host "Lokale Windows-Konfiguration wurde angelegt."
} else {
    Write-Host "Vorhandene lokale Windows-Konfiguration bleibt unverändert."
}

Write-Host ""
Write-Host "Einrichtung abgeschlossen."
Write-Host "Nächster Schritt: .\.venv\Scripts\python.exe scripts\check_windows_setup.py --config config\windows-sources.yaml"
Write-Host "Danach: .\.venv\Scripts\python.exe scripts\run_windows_collector.py --config config\windows-sources.yaml --once"
Write-Host "Das Skript aktiviert keine Audit-Richtlinien und führt keine Protokoll-Löschung oder Firewall-Änderung aus."
