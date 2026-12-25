$ErrorActionPreference = "Continue"
& (Join-Path $PSScriptRoot "stop_mini_soc.ps1")

foreach ($TaskName in @("MiniSOC-Collector", "MiniSOC-Dashboard")) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Continue
        Write-Host "Aufgabe '$TaskName' entfernt."
    }
}
Write-Host "Autostart wurde entfernt. Projektdateien und data\soc.db bleiben erhalten."
