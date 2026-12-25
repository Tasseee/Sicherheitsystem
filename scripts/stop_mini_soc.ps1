$ErrorActionPreference = "Continue"
foreach ($TaskName in @("MiniSOC-Collector", "MiniSOC-Dashboard")) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "$TaskName ist nicht installiert."
        continue
    }
    if ($task.State -eq "Running") {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction Continue
        Write-Host "$TaskName gestoppt."
    } else {
        Write-Host "$TaskName läuft nicht."
    }
}
