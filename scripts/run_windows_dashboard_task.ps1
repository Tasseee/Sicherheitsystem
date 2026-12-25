$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$Runtime = Join-Path $env:LOCALAPPDATA "MiniSOC\Runtime"
if (-not (Test-Path $Python)) { throw "Mini-SOC Python-Umgebung fehlt." }
New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
Get-ChildItem -Path $Runtime -Filter "dashboard-*.log" -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -Skip 10 | Remove-Item -Force -ErrorAction SilentlyContinue
$Log = Join-Path $Runtime ("dashboard-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
"Mini-SOC dashboard started: $(Get-Date -Format o)" | Out-File -FilePath $Log -Encoding utf8
Push-Location $ProjectRoot
try {
    & $Python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false *>&1 | Out-File -FilePath $Log -Append -Encoding utf8
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "Streamlit exited with code $code. See $Log" }
} catch {
    $_ | Out-File -FilePath $Log -Append -Encoding utf8
    throw
} finally {
    Pop-Location
}
