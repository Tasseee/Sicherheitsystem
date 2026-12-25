param(
    [switch]$SkipAutostart
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$ConsoleUi = Join-Path $PSScriptRoot "console_ui.ps1"
if (-not (Test-Path -LiteralPath $ConsoleUi)) {
    throw "Konsolen-UI fehlt: $ConsoleUi"
}
. $ConsoleUi

if ($env:OS -ne "Windows_NT") {
    throw "Dieses Installationsskript benötigt Windows."
}

Write-MiniSocRule
Write-Host "  MINI-SOC  //  INSTALLATIONSPROZESS" -ForegroundColor White
Write-MiniSocRule

# Prefer the official install manager, then the legacy py launcher, then a compatible python.exe.
$PythonCommand = $null
$PythonArguments = @()

$PythonCommand = Get-Command pymanager -ErrorAction SilentlyContinue
if ($PythonCommand) {
    foreach ($version in @("3.13", "3.12", "3.11")) {
        & $PythonCommand.Source exec "-V:$version" -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) {
            $PythonArguments = @("exec", "-V:$version")
            break
        }
    }
    if ($PythonArguments.Count -eq 0) {
        $PythonCommand = $null
    }
}

if (-not $PythonCommand) {
    $PythonCommand = Get-Command py -ErrorAction SilentlyContinue
    if ($PythonCommand) {
        foreach ($version in @("3.13", "3.12", "3.11")) {
            & $PythonCommand.Source "-$version" -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)" *> $null
            if ($LASTEXITCODE -eq 0) {
                $PythonArguments = @("-$version")
                break
            }
        }
        if ($PythonArguments.Count -eq 0) {
            $PythonCommand = $null
        }
    }
}

if (-not $PythonCommand) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PythonCommand -or $PythonCommand.Source -match '[\\/]Microsoft[\\/]WindowsApps[\\/]python(?:3)?\.exe$') {
        throw "Kein unterstütztes Python 3.11-3.13 gefunden. Starte START_MINISOC.bat, um Python automatisch zu installieren."
    }
    & $PythonCommand.Source -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)" *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "Mini-SOC benötigt Python 3.11, 3.12 oder 3.13."
    }
}

$pythonLabel = $PythonCommand.Source
if ($PythonArguments.Count -gt 0) {
    $pythonLabel = "$pythonLabel $($PythonArguments -join ' ')"
}
Write-MiniSocStatus -Kind OK -Message "Python-Laufzeit ausgewählt: $pythonLabel"
$env:PIP_PROGRESS_BAR = "on"

$VenvPath = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-MiniSocStep -Number 1 -Total 7 -Title "VIRTUELLE PYTHON-UMGEBUNG"
    Write-MiniSocStatus -Kind INFO -Message "Erstelle lokale .venv-Umgebung..."
    $VenvArguments = @()
    $VenvArguments += $PythonArguments
    $VenvArguments += @("-m", "venv", $VenvPath)
    & $PythonCommand.Source @VenvArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Virtuelle Umgebung konnte nicht erstellt werden."
    }
    Write-MiniSocStatus -Kind OK -Message "Virtuelle Umgebung wurde erstellt."
} else {
    Write-MiniSocStep -Number 1 -Total 7 -Title "VIRTUELLE PYTHON-UMGEBUNG"
    Write-MiniSocStatus -Kind OK -Message "Vorhandene .venv-Umgebung wird weiterverwendet."
}

Write-MiniSocStep -Number 2 -Total 7 -Title "ABHÄNGIGKEITEN HERUNTERLADEN"
Write-MiniSocStatus -Kind DOWNLOAD -Message "Aktualisiere pip und installiere requirements.txt. Download-Fortschritt folgt von pip."
& $VenvPython -m pip install --progress-bar on --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "pip konnte nicht aktualisiert werden."
}
& $VenvPython -m pip install --progress-bar on -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    throw "Abhängigkeitsinstallation fehlgeschlagen."
}
Write-MiniSocStatus -Kind OK -Message "Alle Projektabhängigkeiten sind installiert."

$ConfigPath = Join-Path $ProjectRoot "config\windows-sources.yaml"
$ExamplePath = Join-Path $ProjectRoot "config\windows-sources.example.yaml"
$RestrictedMode = $false
if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExamplePath $ConfigPath
    Write-MiniSocStatus -Kind OK -Message "Lokale Windows-Konfiguration wurde angelegt."
} else {
    Write-MiniSocStatus -Kind INFO -Message "Vorhandene lokale Windows-Konfiguration bleibt unverändert."
}

Push-Location $ProjectRoot
try {
    Write-MiniSocStep -Number 3 -Total 7 -Title "AUTOMATISIERTE TESTS"
    Write-MiniSocStatus -Kind INFO -Message "Führe die vollständige Test-Suite aus..."
    & $VenvPython -m pytest -q
    if ($LASTEXITCODE -ne 0) {
        throw "Automatisierte Tests fehlgeschlagen. Autostart wurde nicht eingerichtet."
    }
    Write-MiniSocStatus -Kind OK -Message "Alle automatisierten Tests sind bestanden."

    Write-MiniSocStep -Number 4 -Total 7 -Title "PYTHON SYNTAX-CHECK"
    Write-MiniSocStatus -Kind INFO -Message "Prüfe Python-Module auf Syntaxfehler..."
    & $VenvPython -m compileall -q src dashboard tests scripts
    if ($LASTEXITCODE -ne 0) {
        throw "Python-Compilation fehlgeschlagen."
    }
    Write-MiniSocStatus -Kind OK -Message "Python-Module sind syntaktisch korrekt."

    Write-MiniSocStep -Number 5 -Total 7 -Title "WINDOWS EVENTLOG-ZUGRIFF"
    Write-MiniSocStatus -Kind INFO -Message "Prüfe die lokalen Leserechte für Windows-Ereignisprotokolle..."
    & $VenvPython scripts/check_windows_setup.py --config $ConfigPath
    $preflightExit = $LASTEXITCODE
    if ($preflightExit -ne 0) {
        Write-MiniSocStatus -Kind WARN -Message "Mindestens ein aktivierter Windows-Kanal ist nicht lesbar."
        Write-Host ""
        Write-Host "  Du kannst abbrechen und die Leseberechtigung später gezielt prüfen." -ForegroundColor White
        Write-Host "  Oder ausdrücklich im eingeschränkten Modus fortfahren:" -ForegroundColor White
        Write-Host "  - Nur Kanäle mit eindeutigem 'Access is denied' werden deaktiviert." -ForegroundColor Yellow
        Write-Host "  - Andere Fehler führen weiterhin zum Abbruch." -ForegroundColor Yellow
        Write-Host "  - Die bisherige Konfiguration wird vorher als Backup gesichert." -ForegroundColor Yellow
        Write-Host "  - Security deaktiviert bedeutet: keine Windows-Login-/Security-Erkennungen." -ForegroundColor Red
        $choice = Read-Host "Eingeschränkten Modus aktivieren und fortfahren? [j/N]"
        if ($choice -match '^[JjYy]

    Write-MiniSocStep -Number 6 -Total 7 -Title "COLLECTOR TESTLAUF"
    Write-MiniSocStatus -Kind INFO -Message "Führe einen einmaligen Collector-Lauf durch..."
    & $VenvPython scripts/run_windows_collector.py --config $ConfigPath --once
    if ($LASTEXITCODE -ne 0) {
        throw "Collector-Testlauf fehlgeschlagen. Prüfe die Ausgabe oben; Autostart wurde nicht eingerichtet."
    }
    Write-MiniSocStatus -Kind OK -Message "Collector-Testlauf wurde erfolgreich abgeschlossen."
} finally {
    Pop-Location
}

if (-not $SkipAutostart) {
    Write-MiniSocStep -Number 7 -Total 7 -Title "AUTOSTART UND DASHBOARD"
    Write-MiniSocStatus -Kind INFO -Message "Richte Autostart für dieses Windows-Benutzerkonto ein..."
    $AutostartScript = Join-Path $PSScriptRoot "install_windows_autostart.ps1"
    & $AutostartScript

    $DashboardReady = $false
    Write-MiniSocStatus -Kind INFO -Message "Warte auf den Dashboard-Healthcheck..."
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8501/_stcore/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) {
                $DashboardReady = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }

    $CollectorReady = $false
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        $collectorTask = Get-ScheduledTask -TaskName "MiniSOC-Collector" -ErrorAction SilentlyContinue
        if ($null -ne $collectorTask -and $collectorTask.State -eq "Running") {
            $CollectorReady = $true
            break
        }
        Start-Sleep -Seconds 1
    }

    if (-not $DashboardReady -or -not $CollectorReady) {
        Write-MiniSocStatus -Kind FAIL -Message "Collector oder Dashboard wurde nicht erfolgreich gestartet."
        Write-MiniSocStatus -Kind WARN -Message "Autostart-Aufgaben werden zur Sicherheit wieder entfernt."
        & (Join-Path $PSScriptRoot "uninstall_windows.ps1")
        throw "Hintergrund-Smoke-Test fehlgeschlagen. Prüfe die Logs unter %LOCALAPPDATA%\MiniSOC\Runtime."
    }
    Write-MiniSocStatus -Kind OK -Message "Dashboard und Collector laufen."
    Start-Process "http://127.0.0.1:8501"
} else {
    Write-MiniSocStep -Number 7 -Total 7 -Title "AUTOSTART ÜBERSPRUNGEN"
    Write-MiniSocStatus -Kind INFO -Message "Autostart wurde auf Wunsch übersprungen (-SkipAutostart)."
}

if ($RestrictedMode) {
    Write-MiniSocComplete -Message "Installation im eingeschränkten Modus erfolgreich."
    Write-MiniSocStatus -Kind WARN -Message "Einige Windows-Erkennungen sind deaktiviert. Details stehen in config\windows-sources.yaml."
    Write-MiniSocStatus -Kind WARN -Message "Ohne Security-Kanal fehlen Windows-Login- und Security-Log-Erkennungen."
} else {
    Write-MiniSocComplete -Message "Installation und lokale Tests erfolgreich."
}
if (-not $SkipAutostart) {
    Write-MiniSocStatus -Kind OK -Message "Collector und Dashboard starten bei der nächsten Windows-Anmeldung automatisch."
} else {
    Write-MiniSocStatus -Kind INFO -Message "Autostart wurde nicht eingerichtet."
}
Write-MiniSocStatus -Kind OK -Message "Dashboard: http://127.0.0.1:8501"
Write-MiniSocStatus -Kind INFO -Message "Stoppen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1"
Write-MiniSocStatus -Kind INFO -Message "Autostart entfernen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1"
Write-MiniSocStatus -Kind INFO -Message "Hinweis: Der erste Collector-Lauf liest bis zu max_batch_records Events pro Kanal in die lokale SQLite-Datenbank."
) {
            Write-MiniSocStatus -Kind WARN -Message "Richte den eingeschränkten Modus nur für bestätigte Berechtigungsfehler ein..."
            & $VenvPython scripts/configure_windows_sources.py --config $ConfigPath --disable-unreadable
            if ($LASTEXITCODE -ne 0) {
                throw "Der eingeschränkte Modus konnte nicht sicher eingerichtet werden. Die Installation wurde gestoppt."
            }
            & $VenvPython scripts/check_windows_setup.py --config $ConfigPath
            if ($LASTEXITCODE -ne 0) {
                throw "Der erneute Windows-Vorab-Check ist fehlgeschlagen. Es wurden keine Autostart-Aufgaben eingerichtet."
            }
            $RestrictedMode = $true
            Write-MiniSocStatus -Kind OK -Message "Eingeschränkte Konfiguration wurde gespeichert; lesbare Kanäle sind bereit."
        } else {
            throw "Windows-Vorab-Check abgebrochen. Prüfe die Leserechte der genannten Kanäle. Es wurden keine Autostart-Aufgaben eingerichtet."
        }
    } else {
        Write-MiniSocStatus -Kind OK -Message "Alle aktivierten Windows-Ereignisprotokolle sind lesbar."
    }

    Write-MiniSocStep -Number 6 -Total 7 -Title "COLLECTOR TESTLAUF"
    Write-MiniSocStatus -Kind INFO -Message "Führe einen einmaligen Collector-Lauf durch..."
    & $VenvPython scripts/run_windows_collector.py --config $ConfigPath --once
    if ($LASTEXITCODE -ne 0) {
        throw "Collector-Testlauf fehlgeschlagen. Prüfe die Ausgabe oben; Autostart wurde nicht eingerichtet."
    }
    Write-MiniSocStatus -Kind OK -Message "Collector-Testlauf wurde erfolgreich abgeschlossen."
} finally {
    Pop-Location
}

if (-not $SkipAutostart) {
    Write-MiniSocStep -Number 7 -Total 7 -Title "AUTOSTART UND DASHBOARD"
    Write-MiniSocStatus -Kind INFO -Message "Richte Autostart für dieses Windows-Benutzerkonto ein..."
    $AutostartScript = Join-Path $PSScriptRoot "install_windows_autostart.ps1"
    & $AutostartScript

    $DashboardReady = $false
    Write-MiniSocStatus -Kind INFO -Message "Warte auf den Dashboard-Healthcheck..."
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8501/_stcore/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) {
                $DashboardReady = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }

    $CollectorReady = $false
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        $collectorTask = Get-ScheduledTask -TaskName "MiniSOC-Collector" -ErrorAction SilentlyContinue
        if ($null -ne $collectorTask -and $collectorTask.State -eq "Running") {
            $CollectorReady = $true
            break
        }
        Start-Sleep -Seconds 1
    }

    if (-not $DashboardReady -or -not $CollectorReady) {
        Write-MiniSocStatus -Kind FAIL -Message "Collector oder Dashboard wurde nicht erfolgreich gestartet."
        Write-MiniSocStatus -Kind WARN -Message "Autostart-Aufgaben werden zur Sicherheit wieder entfernt."
        & (Join-Path $PSScriptRoot "uninstall_windows.ps1")
        throw "Hintergrund-Smoke-Test fehlgeschlagen. Prüfe die Logs unter %LOCALAPPDATA%\MiniSOC\Runtime."
    }
    Write-MiniSocStatus -Kind OK -Message "Dashboard und Collector laufen."
    Start-Process "http://127.0.0.1:8501"
} else {
    Write-MiniSocStep -Number 7 -Total 7 -Title "AUTOSTART ÜBERSPRUNGEN"
    Write-MiniSocStatus -Kind INFO -Message "Autostart wurde auf Wunsch übersprungen (-SkipAutostart)."
}

Write-MiniSocComplete -Message "Installation und lokale Tests erfolgreich."
if (-not $SkipAutostart) {
    Write-MiniSocStatus -Kind OK -Message "Collector und Dashboard starten bei der nächsten Windows-Anmeldung automatisch."
} else {
    Write-MiniSocStatus -Kind INFO -Message "Autostart wurde nicht eingerichtet."
}
Write-MiniSocStatus -Kind OK -Message "Dashboard: http://127.0.0.1:8501"
Write-MiniSocStatus -Kind INFO -Message "Stoppen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1"
Write-MiniSocStatus -Kind INFO -Message "Autostart entfernen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1"
Write-MiniSocStatus -Kind INFO -Message "Hinweis: Der erste Collector-Lauf liest bis zu max_batch_records Events pro Kanal in die lokale SQLite-Datenbank."
