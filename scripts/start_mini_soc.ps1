$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$Config = Join-Path $ProjectRoot "config\windows-sources.yaml"
$Runtime = Join-Path $env:LOCALAPPDATA "MiniSOC\Runtime"

if (-not (Test-Path $Python)) { throw "Mini-SOC Python-Umgebung fehlt. setup_windows.ps1 erneut ausführen." }
if (-not (Test-Path $Config)) { throw "Windows-Konfiguration fehlt: $Config" }
New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
Get-ChildItem -Path $Runtime -Filter "*.log" -File -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -Skip 20 |
    Remove-Item -Force -ErrorAction SilentlyContinue

function Test-ManagedProcess {
    param([string]$PidFile, [string]$Marker)
    if (-not (Test-Path $PidFile)) { return $false }
    $savedPid = 0
    if (-not [int]::TryParse((Get-Content $PidFile -Raw).Trim(), [ref]$savedPid)) {
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
        return $false
    }
    $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $savedPid" -ErrorAction SilentlyContinue
    if ($null -ne $processInfo -and $processInfo.CommandLine -and $processInfo.CommandLine.Contains($Marker) -and $processInfo.ExecutablePath -and ([IO.Path]::GetFullPath($processInfo.ExecutablePath) -ieq [IO.Path]::GetFullPath($Python))) {
        return $true
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    return $false
}

function Start-ManagedProcess {
    param([string]$Name, [string]$Marker, [string]$Arguments)
    $pidFile = Join-Path $Runtime "$Name.pid"
    if (Test-ManagedProcess -PidFile $pidFile -Marker $Marker) {
        Write-Host "$Name läuft bereits."
        return
    }

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $stdout = Join-Path $Runtime "$Name-$stamp.out.log"
    $stderr = Join-Path $Runtime "$Name-$stamp.err.log"
    $child = Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    Set-Content -Path $pidFile -Value $child.Id -Encoding ASCII
    Write-Host "$Name gestartet (PID $($child.Id))."
}

Start-ManagedProcess -Name "collector" -Marker "run_windows_collector.py" -Arguments 'scripts/run_windows_collector.py --config config/windows-sources.yaml'
Start-ManagedProcess -Name "dashboard" -Marker "streamlit run dashboard/app.py" -Arguments '-m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false'

Write-Host "Mini-SOC läuft im Benutzerkontext. Dashboard: http://127.0.0.1:8501"
