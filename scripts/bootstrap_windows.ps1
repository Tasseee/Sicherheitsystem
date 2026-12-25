$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$ConsoleUi = Join-Path $PSScriptRoot "console_ui.ps1"
if (-not (Test-Path -LiteralPath $ConsoleUi)) {
    throw "Konsolen-UI fehlt: $ConsoleUi"
}
. $ConsoleUi
Initialize-MiniSocConsole
Write-MiniSocBanner
Write-MiniSocStatus -Kind INFO -Message "Automatische Installation wird vorbereitet."
Write-MiniSocStatus -Kind INFO -Message "Das Fenster bitte geöffnet lassen, bis [DONE] erscheint."

# Avoid an implicit "latest" runtime install while probing; install the tested tag explicitly.
$env:PYTHON_MANAGER_AUTOMATIC_INSTALL = "false"

if ($env:OS -ne "Windows_NT") {
    throw "Der automatische Installer benötigt Windows 10 oder neuer."
}

$WindowsApps = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps"
$PythonBin = Join-Path $env:LOCALAPPDATA "Python\bin"
$env:PATH = "$WindowsApps;$PythonBin;$env:PATH"

function Test-CompatiblePython {
    $manager = Get-Command pymanager -ErrorAction SilentlyContinue
    if ($manager) {
        # "exec" launches a runtime and errors when none is installed.
        # "list" only inspects installed runtimes and returns no path when absent.
        foreach ($version in @("3.13", "3.12", "3.11")) {
            $runtimePaths = @(& $manager.Source list --quiet --one --format=exe $version 2>$null)
            if ($LASTEXITCODE -eq 0) {
                foreach ($runtimePath in $runtimePaths) {
                    $runtimePath = ([string]$runtimePath).Trim()
                    if (-not $runtimePath -or -not (Test-Path -LiteralPath $runtimePath -PathType Leaf)) {
                        continue
                    }

                    & $runtimePath -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)" *> $null
                    if ($LASTEXITCODE -eq 0) {
                        Write-MiniSocStatus -Kind OK -Message "Kompatibles Python $version über Python Install Manager gefunden."
                        return $true
                    }
                }
            }
        }
    } else {
        # Only probe the legacy launcher when the install manager is absent.
        # A failed version probe must not abort the bootstrap on a clean PC.
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        if ($launcher) {
            foreach ($version in @("3.13", "3.12", "3.11")) {
                $launcherWorks = $false
                try {
                    & $launcher.Source "-$version" -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)" *> $null
                    $launcherWorks = ($LASTEXITCODE -eq 0)
                } catch {
                    $launcherWorks = $false
                }
                if ($launcherWorks) {
                    Write-MiniSocStatus -Kind OK -Message "Kompatibles Python $version über den Python Launcher gefunden."
                    return $true
                }
            }
        }
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    $pythonIsWindowsAppsAlias = $false
    if ($python) {
        $pythonIsWindowsAppsAlias = (
            $python.Source -ieq (Join-Path $WindowsApps "python.exe") -or
            $python.Source -ieq (Join-Path $WindowsApps "python3.exe")
        )
    }
    if ($python -and -not $pythonIsWindowsAppsAlias) {
        try {
            & $python.Source -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)" *> $null
            if ($LASTEXITCODE -eq 0) {
                Write-MiniSocStatus -Kind OK -Message "Kompatible Python-Version über python.exe gefunden."
                return $true
            }
        } catch {
            # Treat a broken/unlaunchable python.exe as unavailable.
        }
    }

    return $false
}

Write-MiniSocStep -Number 1 -Total 3 -Title "PYTHON RUNTIME PRÜFEN"
if (-not (Test-CompatiblePython)) {
    Write-MiniSocStatus -Kind WARN -Message "Kein unterstütztes Python 3.11-3.13 gefunden."
    Write-MiniSocStatus -Kind INFO -Message "Es wird die getestete Python-Version 3.13 eingerichtet."

    $managerPackage = Get-AppxPackage -Name PythonSoftwareFoundation.PythonManager -ErrorAction SilentlyContinue
    if (-not $managerPackage) {
        $managerInstalled = $false
        $winget = Get-Command winget -ErrorAction SilentlyContinue

        if ($winget) {
            Write-MiniSocStatus -Kind DOWNLOAD -Message "Lade den offiziellen Python Install Manager über WinGet..."
            & $winget.Source install 9NQ7512CXL7T -e --accept-package-agreements --disable-interactivity
            if ($LASTEXITCODE -eq 0) {
                $managerInstalled = $true
                Write-MiniSocStatus -Kind OK -Message "Python Install Manager wurde installiert."
            } else {
                Write-MiniSocStatus -Kind WARN -Message "WinGet meldet einen Fehler. Installationsstatus wird geprüft."
                $managerPackage = Get-AppxPackage -Name PythonSoftwareFoundation.PythonManager -ErrorAction SilentlyContinue
                $managerInstalled = [bool]$managerPackage
            }
        }

        if (-not $managerInstalled) {
            try {
                Write-MiniSocStatus -Kind DOWNLOAD -Message "Installiere Python Install Manager über die offizielle Python-AppInstaller-Quelle..."
                Add-AppxPackage -AppInstallerFile "https://www.python.org/ftp/python/pymanager/pymanager.appinstaller"
                $managerInstalled = $true
                Write-MiniSocStatus -Kind OK -Message "Python Install Manager wurde installiert."
            } catch {
                throw "Python Install Manager konnte nicht installiert werden. Prüfe Internetzugriff und Windows-App-Installationen. Details: $($_.Exception.Message)"
            }
        }
    } else {
        Write-MiniSocStatus -Kind OK -Message "Python Install Manager ist bereits vorhanden."
    }

    $env:PATH = "$WindowsApps;$PythonBin;$env:PATH"
    $managerCommand = $null
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $managerCommand = Get-Command pymanager -ErrorAction SilentlyContinue
        if (-not $managerCommand) {
            $managerAlias = Join-Path $WindowsApps "pymanager.exe"
            if (Test-Path $managerAlias) {
                $managerCommand = [pscustomobject]@{ Source = $managerAlias }
            }
        }
        if ($managerCommand) { break }
        Start-Sleep -Seconds 2
    }

    if (-not $managerCommand) {
        throw "Python Install Manager wurde installiert, aber der Befehl 'pymanager' ist noch nicht verfügbar. Melde dich einmal bei Windows ab und wieder an und starte START_MINISOC.bat erneut."
    }

    # The manager configuration checker is optional. This bootstrap uses the
    # explicit manager command and installs a pinned, CI-tested runtime directly.
    # Skip the checker before a runtime is available; automatic runtime selection
    # remains disabled during probing.
    Write-MiniSocStatus -Kind INFO -Message "Überspringe den optionalen Manager-Konfigurationscheck."
    Write-MiniSocStatus -Kind DOWNLOAD -Message "Lade Python 3.13 herunter und installiere die getestete Laufzeit..."
    # Keep the manager's native download progress visible in the console.
    & $managerCommand.Source install 3.13
    if ($LASTEXITCODE -ne 0) {
        throw "Python 3.13 konnte nicht heruntergeladen/installiert werden."
    }
    Write-MiniSocStatus -Kind OK -Message "Python 3.13 wurde installiert."

    $env:PATH = "$WindowsApps;$PythonBin;$env:PATH"
    if (-not (Test-CompatiblePython)) {
        throw "Python 3.13 wurde installiert, ist aber nicht startbar. Starte Windows neu und versuche es erneut."
    }
} else {
    Write-MiniSocStatus -Kind OK -Message "Ein passendes Python ist bereits installiert. Kein Download erforderlich."
}

Write-MiniSocStep -Number 2 -Total 3 -Title "MINI-SOC EINRICHTEN"
Write-MiniSocStatus -Kind INFO -Message "Installation, Tests und Autostart werden gestartet."
$setupScript = Join-Path $PSScriptRoot "setup_windows.ps1"
if (-not (Test-Path $setupScript)) {
    throw "Installationsskript fehlt: $setupScript"
}
& $setupScript

if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    throw "Mini-SOC-Installation ist fehlgeschlagen (Exitcode $LASTEXITCODE)."
}

Write-MiniSocStep -Number 3 -Total 3 -Title "ABSCHLUSS"
Write-MiniSocComplete -Message "Mini-SOC-Setup wurde erfolgreich beendet."
Write-MiniSocStatus -Kind OK -Message "Dashboard: http://127.0.0.1:8501"
