$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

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
        # "exec" tries to launch (and may auto-install) a runtime. That is not a
        # safe probe when no runtime is installed and automatic installs are off.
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
                        Write-Host "Kompatibles Python $version über Python Install Manager gefunden."
                        return $true
                    }
                }
            }
        }
    } else {
        # Only probe the legacy launcher when the install manager is absent.
        # On current Windows installs, "py" is often another manager alias;
        # invoking it with no installed runtime would fail in the same way.
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        if ($launcher) {
            foreach ($version in @("3.13", "3.12", "3.11")) {
                & $launcher.Source "-$version" -c "import sys; sys.exit(0 if sys.version_info[:2] == tuple(map(int, '$version'.split('.'))) else 1)" *> $null
                if ($LASTEXITCODE -eq 0) {
                    Write-Host "Kompatibles Python $version über den Python Launcher gefunden."
                    return $true
                }
            }
        }
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python -and $python.Source -notmatch '[\\/]Microsoft[\\/]WindowsApps[\\/]python(?:3)?\.exe

if (-not (Test-CompatiblePython)) {
    Write-Host ""
    Write-Host "Kein unterstütztes Python 3.11-3.13 gefunden."
    Write-Host "Installiere jetzt den offiziellen Python Install Manager..."

    $managerPackage = Get-AppxPackage -Name PythonSoftwareFoundation.PythonManager -ErrorAction SilentlyContinue
    if (-not $managerPackage) {
        $managerInstalled = $false
        $winget = Get-Command winget -ErrorAction SilentlyContinue

        if ($winget) {
            Write-Host "Lade Python Install Manager über WinGet (offizielle Python-Paket-ID)..."
            & $winget.Source install 9NQ7512CXL7T -e --accept-package-agreements --disable-interactivity
            if ($LASTEXITCODE -eq 0) {
                $managerInstalled = $true
            } else {
                Write-Warning "WinGet-Installation schlug fehl. Prüfe, ob der Manager dennoch installiert wurde."
                $managerPackage = Get-AppxPackage -Name PythonSoftwareFoundation.PythonManager -ErrorAction SilentlyContinue
                $managerInstalled = [bool]$managerPackage
            }
        }

        if (-not $managerInstalled) {
            try {
                Add-AppxPackage -AppInstallerFile "https://www.python.org/ftp/python/pymanager/pymanager.appinstaller"
                $managerInstalled = $true
            } catch {
                throw "Python Install Manager konnte nicht installiert werden. Prüfe Internetzugriff und Windows-App-Installationen. Details: $($_.Exception.Message)"
            }
        }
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
    Write-Host "Überspringe den optionalen Manager-Konfigurationscheck."
    Write-Host "Lade die vom Projekt getestete Python-Version 3.13 herunter und installiere sie..."
    & $managerCommand.Source install -q 3.13
    if ($LASTEXITCODE -ne 0) {
        throw "Python 3.13 konnte nicht heruntergeladen/installiert werden."
    }

    $env:PATH = "$WindowsApps;$PythonBin;$env:PATH"
    if (-not (Test-CompatiblePython)) {
        throw "Python 3.13 wurde installiert, ist aber nicht startbar. Starte Windows neu und versuche es erneut."
    }
} else {
    Write-Host "Ein passendes Python ist bereits installiert. Kein Download erforderlich."
}

Write-Host ""
Write-Host "Starte Mini-SOC-Installation, Tests und Autostart..."
$setupScript = Join-Path $PSScriptRoot "setup_windows.ps1"
if (-not (Test-Path $setupScript)) {
    throw "Installationsskript fehlt: $setupScript"
}
& $setupScript

if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    throw "Mini-SOC-Installation ist fehlgeschlagen (Exitcode $LASTEXITCODE)."
}

Write-Host ""
Write-Host "Alles abgeschlossen. Das Dashboard sollte sich im Browser geöffnet haben."
Write-Host "Adresse: http://127.0.0.1:8501"
) {
        & $python.Source -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "Kompatible Python-Version über python.exe gefunden."
            return $true
        }
    }

    return $false
}

if (-not (Test-CompatiblePython)) {
    Write-Host ""
    Write-Host "Kein unterstütztes Python 3.11-3.13 gefunden."
    Write-Host "Installiere jetzt den offiziellen Python Install Manager..."

    $managerPackage = Get-AppxPackage -Name PythonSoftwareFoundation.PythonManager -ErrorAction SilentlyContinue
    if (-not $managerPackage) {
        $managerInstalled = $false
        $winget = Get-Command winget -ErrorAction SilentlyContinue

        if ($winget) {
            Write-Host "Lade Python Install Manager über WinGet (offizielle Python-Paket-ID)..."
            & $winget.Source install 9NQ7512CXL7T -e --accept-package-agreements --disable-interactivity
            if ($LASTEXITCODE -eq 0) {
                $managerInstalled = $true
            } else {
                Write-Warning "WinGet-Installation schlug fehl. Prüfe, ob der Manager dennoch installiert wurde."
                $managerPackage = Get-AppxPackage -Name PythonSoftwareFoundation.PythonManager -ErrorAction SilentlyContinue
                $managerInstalled = [bool]$managerPackage
            }
        }

        if (-not $managerInstalled) {
            try {
                Add-AppxPackage -AppInstallerFile "https://www.python.org/ftp/python/pymanager/pymanager.appinstaller"
                $managerInstalled = $true
            } catch {
                throw "Python Install Manager konnte nicht installiert werden. Prüfe Internetzugriff und Windows-App-Installationen. Details: $($_.Exception.Message)"
            }
        }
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
    Write-Host "Überspringe den optionalen Manager-Konfigurationscheck."
    Write-Host "Lade die vom Projekt getestete Python-Version 3.13 herunter und installiere sie..."
    & $managerCommand.Source install -q 3.13
    if ($LASTEXITCODE -ne 0) {
        throw "Python 3.13 konnte nicht heruntergeladen/installiert werden."
    }

    $env:PATH = "$WindowsApps;$PythonBin;$env:PATH"
    if (-not (Test-CompatiblePython)) {
        throw "Python 3.13 wurde installiert, ist aber nicht startbar. Starte Windows neu und versuche es erneut."
    }
} else {
    Write-Host "Ein passendes Python ist bereits installiert. Kein Download erforderlich."
}

Write-Host ""
Write-Host "Starte Mini-SOC-Installation, Tests und Autostart..."
$setupScript = Join-Path $PSScriptRoot "setup_windows.ps1"
if (-not (Test-Path $setupScript)) {
    throw "Installationsskript fehlt: $setupScript"
}
& $setupScript

if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    throw "Mini-SOC-Installation ist fehlgeschlagen (Exitcode $LASTEXITCODE)."
}

Write-Host ""
Write-Host "Alles abgeschlossen. Das Dashboard sollte sich im Browser geöffnet haben."
Write-Host "Adresse: http://127.0.0.1:8501"
