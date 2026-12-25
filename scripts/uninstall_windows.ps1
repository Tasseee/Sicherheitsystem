$ErrorActionPreference = "Stop"
$TaskName = "MiniSOC-Start"
$Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $Task) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Autostart entfernt."
} else {
    Write-Host "Kein Mini-SOC-Autostart registriert."
}

& (Join-Path $PSScriptRoot "stop_mini_soc.ps1")
Write-Host "Mini-SOC wurde aus dem Autostart entfernt und laufende Mini-SOC-Prozesse wurden beendet."
Write-Host "Projektdateien und data\soc.db bleiben erhalten."
