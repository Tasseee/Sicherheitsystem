$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$TaskNames = @(
    @{ Name = "MiniSOC-Collector"; Script = "run_windows_collector_task.ps1" },
    @{ Name = "MiniSOC-Dashboard"; Script = "run_windows_dashboard_task.ps1" }
)
$CurrentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$WindowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

if (-not (Test-Path $WindowsPowerShell)) { throw "Windows PowerShell wurde nicht gefunden: $WindowsPowerShell" }

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
$principal = New-ScheduledTaskPrincipal -UserId $CurrentUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

foreach ($item in $TaskNames) {
    $runnerScript = Join-Path $PSScriptRoot $item.Script
    if (-not (Test-Path $runnerScript)) { throw "Task-Skript fehlt: $runnerScript" }
    $argument = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $runnerScript + '"'
    $action = New-ScheduledTaskAction -Execute $WindowsPowerShell -Argument $argument -WorkingDirectory $ProjectRoot
    Register-ScheduledTask -TaskName $item.Name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Mini-SOC: $($item.Name)" -Force | Out-Null
    Write-Host "Aufgabe '$($item.Name)' für $CurrentUser registriert."
}

& (Join-Path $PSScriptRoot "start_mini_soc.ps1")
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Mini-SOC-Aufgaben konnten nicht gestartet werden." }
