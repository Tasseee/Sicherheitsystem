$ErrorActionPreference = "Stop"
$StartScript = Join-Path $PSScriptRoot "start_mini_soc.ps1"
$TaskName = "MiniSOC-Start"
$CurrentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$WindowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

if (-not (Test-Path $WindowsPowerShell)) { throw "Windows PowerShell wurde nicht gefunden: $WindowsPowerShell" }
if (-not (Test-Path $StartScript)) { throw "Startskript fehlt: $StartScript" }

$argument = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $StartScript + '"'
$action = New-ScheduledTaskAction -Execute $WindowsPowerShell -Argument $argument
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
$principal = New-ScheduledTaskPrincipal -UserId $CurrentUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Startet Mini-SOC Collector und lokales Dashboard bei der Anmeldung dieses Benutzers." -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Autostart '$TaskName' wurde für $CurrentUser eingerichtet und gestartet."
Write-Host "Aus Sicherheitsgründen läuft die Aufgabe mit normalen Benutzerrechten."
