param(
    [switch]$SkipAutostart
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

if ($env:OS -ne "Windows_NT") { throw "Dieses Installationsskript benötigt Windows." }

$PythonArguments = @()
$PythonCommand = Get-Command pymanager -ErrorAction SilentlyContinue
if ($PythonCommand) {
    foreach ($version in @("3.13", "3.12", "3.11")) {
        & $PythonCommand.Source exec "-V:$version" -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)"
        if ($LASTEXITCODE -eq 0) {
            $PythonArguments = @("exec", "-V:$version")
            break
        }
    }
    if ($PythonArguments.Count -eq 0) { $PythonCommand = $null }
}
if (-not $PythonCommand) {
    $PythonCommand = Get-Command py -ErrorAction SilentlyContinue
    if ($PythonCommand) {
        foreach ($version in @("3.13", "3.12", "3.11")) {
            & $PythonCommand.Source "-$version" -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)"
            if ($LASTEXITCODE -eq 0) {
                $PythonArguments = @("-$version")
                break
            }
        }
        if ($PythonArguments.Count -eq 0) { $PythonCommand = $null }
    }
}
if (-not $PythonCommand) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PythonCommand -or $PythonCommand.Source -match '[\\/]Microsoft[\\/]WindowsApps[\\/]python(?:3)?\.exe
if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/7] Erstelle lokale Python-Umgebung..."
    & $PythonCommand.Source @PythonArguments -m venv (Join-Path $ProjectRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Virtuelle Umgebung konnte nicht erstellt werden." }
} else {
    Write-Host "[1/7] Vorhandene Python-Umgebung wird verwendet."
}

Write-Host "[2/7] Installiere Projektabhängigkeiten..."
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip konnte nicht aktualisiert werden." }
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Abhängigkeitsinstallation fehlgeschlagen." }

$ConfigPath = Join-Path $ProjectRoot "config\windows-sources.yaml"
$ExamplePath = Join-Path $ProjectRoot "config\windows-sources.example.yaml"
if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExamplePath $ConfigPath
    Write-Host "Lokale Windows-Konfiguration wurde angelegt."
} else {
    Write-Host "Vorhandene lokale Windows-Konfiguration bleibt unverändert."
}

Push-Location $ProjectRoot
try {
    Write-Host "[3/7] Führe die vollständige automatisierte Test-Suite aus..."
    & $VenvPython -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Automatisierte Tests fehlgeschlagen. Autostart wurde nicht eingerichtet." }

    Write-Host "[4/7] Prüfe Python-Module auf Syntaxfehler..."
    & $VenvPython -m compileall -q src dashboard tests scripts
    if ($LASTEXITCODE -ne 0) { throw "Python-Compilation fehlgeschlagen." }

    Write-Host "[5/7] Prüfe die lokalen Windows-Eventlog-Leserechte..."
    & $VenvPython scripts/check_windows_setup.py --config $ConfigPath
    if ($LASTEXITCODE -ne 0) {
        throw "Windows-Vorab-Check fehlgeschlagen. Prüfe die Leserechte der konfigurierten Kanäle. Es wurden keine Autostart-Aufgaben eingerichtet."
    }

    Write-Host "[6/7] Führe einen echten einmaligen Collector-Lauf aus..."
    & $VenvPython scripts/run_windows_collector.py --config $ConfigPath --once
    if ($LASTEXITCODE -ne 0) {
        throw "Collector-Testlauf fehlgeschlagen. Prüfe die Ausgabe oben; Autostart wurde nicht eingerichtet."
    }
} finally {
    Pop-Location
}

if (-not $SkipAutostart) {
    Write-Host "[7/7] Richte Autostart für diesen Windows-Benutzer ein..."
    $WindowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $AutostartScript = Join-Path $PSScriptRoot "install_windows_autostart.ps1"
    & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File $AutostartScript
    if ($LASTEXITCODE -ne 0) { throw "Autostart konnte nicht eingerichtet werden." }

    $DashboardReady = $false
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
        Write-Warning "Collector oder Dashboard wurde nicht erfolgreich gestartet. Entferne den Autostart wieder."
        & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "uninstall_windows.ps1")
        throw "Hintergrund-Smoke-Test fehlgeschlagen. Prüfe die Logs unter %LOCALAPPDATA%\MiniSOC\Runtime."
    }
    Start-Process "http://127.0.0.1:8501"
} else {
    Write-Host "Autostart wurde auf Wunsch übersprungen (-SkipAutostart)."
}

Write-Host ""
Write-Host "Mini-SOC: Installation und lokale Tests erfolgreich."
if (-not $SkipAutostart) {
    Write-Host "Collector und Dashboard starten bei der nächsten Windows-Anmeldung automatisch."
} else {
    Write-Host "Autostart wurde nicht eingerichtet."
}
Write-Host "Dashboard: http://127.0.0.1:8501"
Write-Host "Stoppen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1"
Write-Host "Deinstallieren: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1"
Write-Host "Hinweis: Der einmalige Collector-Test liest beim ersten Lauf bis zu max_batch_records aktuelle Events pro Kanal in die lokale SQLite-Datenbank."
) {
        throw "Kein unterstütztes Python 3.11-3.13 gefunden. Starte START_MINISOC.bat, um Python automatisch zu installieren."
    }
    & $PythonCommand.Source -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Mini-SOC benötigt Python 3.11, 3.12 oder 3.13." }
}

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/7] Erstelle lokale Python-Umgebung..."
    & $PythonCommand.Source @PythonArguments -m venv (Join-Path $ProjectRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Virtuelle Umgebung konnte nicht erstellt werden." }
} else {
    Write-Host "[1/7] Vorhandene Python-Umgebung wird verwendet."
}

Write-Host "[2/7] Installiere Projektabhängigkeiten..."
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip konnte nicht aktualisiert werden." }
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Abhängigkeitsinstallation fehlgeschlagen." }

$ConfigPath = Join-Path $ProjectRoot "config\windows-sources.yaml"
$ExamplePath = Join-Path $ProjectRoot "config\windows-sources.example.yaml"
if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExamplePath $ConfigPath
    Write-Host "Lokale Windows-Konfiguration wurde angelegt."
} else {
    Write-Host "Vorhandene lokale Windows-Konfiguration bleibt unverändert."
}

Push-Location $ProjectRoot
try {
    Write-Host "[3/7] Führe die vollständige automatisierte Test-Suite aus..."
    & $VenvPython -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Automatisierte Tests fehlgeschlagen. Autostart wurde nicht eingerichtet." }

    Write-Host "[4/7] Prüfe Python-Module auf Syntaxfehler..."
    & $VenvPython -m compileall -q src dashboard tests scripts
    if ($LASTEXITCODE -ne 0) { throw "Python-Compilation fehlgeschlagen." }

    Write-Host "[5/7] Prüfe die lokalen Windows-Eventlog-Leserechte..."
    & $VenvPython scripts/check_windows_setup.py --config $ConfigPath
    if ($LASTEXITCODE -ne 0) {
        throw "Windows-Vorab-Check fehlgeschlagen. Prüfe die Leserechte der konfigurierten Kanäle. Es wurden keine Autostart-Aufgaben eingerichtet."
    }

    Write-Host "[6/7] Führe einen echten einmaligen Collector-Lauf aus..."
    & $VenvPython scripts/run_windows_collector.py --config $ConfigPath --once
    if ($LASTEXITCODE -ne 0) {
        throw "Collector-Testlauf fehlgeschlagen. Prüfe die Ausgabe oben; Autostart wurde nicht eingerichtet."
    }
} finally {
    Pop-Location
}

if (-not $SkipAutostart) {
    Write-Host "[7/7] Richte Autostart für diesen Windows-Benutzer ein..."
    $WindowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $AutostartScript = Join-Path $PSScriptRoot "install_windows_autostart.ps1"
    & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File $AutostartScript
    if ($LASTEXITCODE -ne 0) { throw "Autostart konnte nicht eingerichtet werden." }

    $DashboardReady = $false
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
        Write-Warning "Collector oder Dashboard wurde nicht erfolgreich gestartet. Entferne den Autostart wieder."
        & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "uninstall_windows.ps1")
        throw "Hintergrund-Smoke-Test fehlgeschlagen. Prüfe die Logs unter %LOCALAPPDATA%\MiniSOC\Runtime."
    }
    Start-Process "http://127.0.0.1:8501"
} else {
    Write-Host "Autostart wurde auf Wunsch übersprungen (-SkipAutostart)."
}

Write-Host ""
Write-Host "Mini-SOC: Installation und lokale Tests erfolgreich."
if (-not $SkipAutostart) {
    Write-Host "Collector und Dashboard starten bei der nächsten Windows-Anmeldung automatisch."
} else {
    Write-Host "Autostart wurde nicht eingerichtet."
}
Write-Host "Dashboard: http://127.0.0.1:8501"
Write-Host "Stoppen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1"
Write-Host "Deinstallieren: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1"
Write-Host "Hinweis: Der einmalige Collector-Test liest beim ersten Lauf bis zu max_batch_records aktuelle Events pro Kanal in die lokale SQLite-Datenbank."
) {
        throw "Kein unterstütztes Python 3.11-3.13 gefunden. Starte START_MINISOC.bat, um Python automatisch zu installieren."
    }
    & $PythonCommand.Source -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Mini-SOC benötigt Python 3.11, 3.12 oder 3.13." }
}

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/7] Erstelle lokale Python-Umgebung..."
    & $PythonCommand.Source @PythonArguments -m venv (Join-Path $ProjectRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Virtuelle Umgebung konnte nicht erstellt werden." }
} else {
    Write-Host "[1/7] Vorhandene Python-Umgebung wird verwendet."
}

Write-Host "[2/7] Installiere Projektabhängigkeiten..."
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip konnte nicht aktualisiert werden." }
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Abhängigkeitsinstallation fehlgeschlagen." }

$ConfigPath = Join-Path $ProjectRoot "config\windows-sources.yaml"
$ExamplePath = Join-Path $ProjectRoot "config\windows-sources.example.yaml"
if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExamplePath $ConfigPath
    Write-Host "Lokale Windows-Konfiguration wurde angelegt."
} else {
    Write-Host "Vorhandene lokale Windows-Konfiguration bleibt unverändert."
}

Push-Location $ProjectRoot
try {
    Write-Host "[3/7] Führe die vollständige automatisierte Test-Suite aus..."
    & $VenvPython -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Automatisierte Tests fehlgeschlagen. Autostart wurde nicht eingerichtet." }

    Write-Host "[4/7] Prüfe Python-Module auf Syntaxfehler..."
    & $VenvPython -m compileall -q src dashboard tests scripts
    if ($LASTEXITCODE -ne 0) { throw "Python-Compilation fehlgeschlagen." }

    Write-Host "[5/7] Prüfe die lokalen Windows-Eventlog-Leserechte..."
    & $VenvPython scripts/check_windows_setup.py --config $ConfigPath
    if ($LASTEXITCODE -ne 0) {
        throw "Windows-Vorab-Check fehlgeschlagen. Prüfe die Leserechte der konfigurierten Kanäle. Es wurden keine Autostart-Aufgaben eingerichtet."
    }

    Write-Host "[6/7] Führe einen echten einmaligen Collector-Lauf aus..."
    & $VenvPython scripts/run_windows_collector.py --config $ConfigPath --once
    if ($LASTEXITCODE -ne 0) {
        throw "Collector-Testlauf fehlgeschlagen. Prüfe die Ausgabe oben; Autostart wurde nicht eingerichtet."
    }
} finally {
    Pop-Location
}

if (-not $SkipAutostart) {
    Write-Host "[7/7] Richte Autostart für diesen Windows-Benutzer ein..."
    $WindowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $AutostartScript = Join-Path $PSScriptRoot "install_windows_autostart.ps1"
    & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File $AutostartScript
    if ($LASTEXITCODE -ne 0) { throw "Autostart konnte nicht eingerichtet werden." }

    $DashboardReady = $false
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
        Write-Warning "Collector oder Dashboard wurde nicht erfolgreich gestartet. Entferne den Autostart wieder."
        & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "uninstall_windows.ps1")
        throw "Hintergrund-Smoke-Test fehlgeschlagen. Prüfe die Logs unter %LOCALAPPDATA%\MiniSOC\Runtime."
    }
    Start-Process "http://127.0.0.1:8501"
} else {
    Write-Host "Autostart wurde auf Wunsch übersprungen (-SkipAutostart)."
}

Write-Host ""
Write-Host "Mini-SOC: Installation und lokale Tests erfolgreich."
if (-not $SkipAutostart) {
    Write-Host "Collector und Dashboard starten bei der nächsten Windows-Anmeldung automatisch."
} else {
    Write-Host "Autostart wurde nicht eingerichtet."
}
Write-Host "Dashboard: http://127.0.0.1:8501"
Write-Host "Stoppen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1"
Write-Host "Deinstallieren: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1"
Write-Host "Hinweis: Der einmalige Collector-Test liest beim ersten Lauf bis zu max_batch_records aktuelle Events pro Kanal in die lokale SQLite-Datenbank."
) {
        throw "Kein unterstütztes Python 3.11-3.13 gefunden. Starte START_MINISOC.bat, um Python automatisch zu installieren."
    }
    & $PythonCommand.Source -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Mini-SOC benötigt Python 3.11, 3.12 oder 3.13." }
}

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/7] Erstelle lokale Python-Umgebung..."
    & $PythonCommand.Source @PythonArguments -m venv (Join-Path $ProjectRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Virtuelle Umgebung konnte nicht erstellt werden." }
} else {
    Write-Host "[1/7] Vorhandene Python-Umgebung wird verwendet."
}

Write-Host "[2/7] Installiere Projektabhängigkeiten..."
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip konnte nicht aktualisiert werden." }
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Abhängigkeitsinstallation fehlgeschlagen." }

$ConfigPath = Join-Path $ProjectRoot "config\windows-sources.yaml"
$ExamplePath = Join-Path $ProjectRoot "config\windows-sources.example.yaml"
if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExamplePath $ConfigPath
    Write-Host "Lokale Windows-Konfiguration wurde angelegt."
} else {
    Write-Host "Vorhandene lokale Windows-Konfiguration bleibt unverändert."
}

Push-Location $ProjectRoot
try {
    Write-Host "[3/7] Führe die vollständige automatisierte Test-Suite aus..."
    & $VenvPython -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Automatisierte Tests fehlgeschlagen. Autostart wurde nicht eingerichtet." }

    Write-Host "[4/7] Prüfe Python-Module auf Syntaxfehler..."
    & $VenvPython -m compileall -q src dashboard tests scripts
    if ($LASTEXITCODE -ne 0) { throw "Python-Compilation fehlgeschlagen." }

    Write-Host "[5/7] Prüfe die lokalen Windows-Eventlog-Leserechte..."
    & $VenvPython scripts/check_windows_setup.py --config $ConfigPath
    if ($LASTEXITCODE -ne 0) {
        throw "Windows-Vorab-Check fehlgeschlagen. Prüfe die Leserechte der konfigurierten Kanäle. Es wurden keine Autostart-Aufgaben eingerichtet."
    }

    Write-Host "[6/7] Führe einen echten einmaligen Collector-Lauf aus..."
    & $VenvPython scripts/run_windows_collector.py --config $ConfigPath --once
    if ($LASTEXITCODE -ne 0) {
        throw "Collector-Testlauf fehlgeschlagen. Prüfe die Ausgabe oben; Autostart wurde nicht eingerichtet."
    }
} finally {
    Pop-Location
}

if (-not $SkipAutostart) {
    Write-Host "[7/7] Richte Autostart für diesen Windows-Benutzer ein..."
    $WindowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $AutostartScript = Join-Path $PSScriptRoot "install_windows_autostart.ps1"
    & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File $AutostartScript
    if ($LASTEXITCODE -ne 0) { throw "Autostart konnte nicht eingerichtet werden." }

    $DashboardReady = $false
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
        Write-Warning "Collector oder Dashboard wurde nicht erfolgreich gestartet. Entferne den Autostart wieder."
        & $WindowsPowerShell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "uninstall_windows.ps1")
        throw "Hintergrund-Smoke-Test fehlgeschlagen. Prüfe die Logs unter %LOCALAPPDATA%\MiniSOC\Runtime."
    }
    Start-Process "http://127.0.0.1:8501"
} else {
    Write-Host "Autostart wurde auf Wunsch übersprungen (-SkipAutostart)."
}

Write-Host ""
Write-Host "Mini-SOC: Installation und lokale Tests erfolgreich."
if (-not $SkipAutostart) {
    Write-Host "Collector und Dashboard starten bei der nächsten Windows-Anmeldung automatisch."
} else {
    Write-Host "Autostart wurde nicht eingerichtet."
}
Write-Host "Dashboard: http://127.0.0.1:8501"
Write-Host "Stoppen: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop_mini_soc.ps1"
Write-Host "Deinstallieren: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_windows.ps1"
Write-Host "Hinweis: Der einmalige Collector-Test liest beim ersten Lauf bis zu max_batch_records aktuelle Events pro Kanal in die lokale SQLite-Datenbank."
