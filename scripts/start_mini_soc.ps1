$ErrorActionPreference = "Stop"
$TaskNames = @("MiniSOC-Collector", "MiniSOC-Dashboard")
foreach ($TaskName in $TaskNames) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        throw "Geplante Aufgabe '$TaskName' fehlt. setup_windows.ps1 erneut ausführen."
    }
    if ($task.State -ne "Running") {
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "$TaskName gestartet."
    } else {
        Write-Host "$TaskName läuft bereits."
    }
}
Write-Host "Dashboard: http://127.0.0.1:8501"
