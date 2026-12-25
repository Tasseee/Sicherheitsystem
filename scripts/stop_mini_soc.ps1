$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$Runtime = Join-Path $env:LOCALAPPDATA "MiniSOC\Runtime"

foreach ($name in @("collector", "dashboard")) {
    $pidFile = Join-Path $Runtime "$name.pid"
    if (-not (Test-Path $pidFile)) {
        Write-Host "$name ist nicht als laufend registriert."
        continue
    }

    $savedPid = 0
    if (-not [int]::TryParse((Get-Content $pidFile -Raw).Trim(), [ref]$savedPid)) {
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
        continue
    }

    $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $savedPid" -ErrorAction SilentlyContinue
    $marker = if ($name -eq "collector") { "run_windows_collector.py" } else { "streamlit run dashboard/app.py" }
    $isManaged = ($null -ne $processInfo -and $processInfo.CommandLine -and $processInfo.CommandLine.Contains($marker) -and $processInfo.ExecutablePath -and (Test-Path $Python) -and ([IO.Path]::GetFullPath($processInfo.ExecutablePath) -ieq [IO.Path]::GetFullPath($Python)))

    if ($isManaged) {
        Stop-Process -Id $savedPid -ErrorAction Stop
        Write-Host "$name beendet."
    } else {
        Write-Host "$name läuft nicht mehr oder PID gehört nicht zu Mini-SOC; kein Prozess beendet."
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}
