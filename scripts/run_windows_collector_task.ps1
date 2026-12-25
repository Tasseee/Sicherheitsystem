$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$Config = Join-Path $ProjectRoot "config\windows-sources.yaml"
$Runtime = Join-Path $env:LOCALAPPDATA "MiniSOC\Runtime"
if (-not (Test-Path $Python)) { throw "Mini-SOC Python-Umgebung fehlt." }
if (-not (Test-Path $Config)) { throw "Windows-Konfiguration fehlt." }
New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
Get-ChildItem -Path $Runtime -Filter "collector-*.log" -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -Skip 10 | Remove-Item -Force -ErrorAction SilentlyContinue
$Log = Join-Path $Runtime ("collector-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
"Mini-SOC collector started: $(Get-Date -Format o)" | Out-File -FilePath $Log -Encoding utf8
Push-Location $ProjectRoot
try {
    & $Python scripts/run_windows_collector.py --config $Config *>&1 | Out-File -FilePath $Log -Append -Encoding utf8
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "Windows collector exited with code $code. See $Log" }
} catch {
    $_ | Out-File -FilePath $Log -Append -Encoding utf8
    throw
} finally {
    Pop-Location
}
