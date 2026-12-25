$ErrorActionPreference = "Stop"

try {
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8
} catch {
    # Encoding setup is best-effort; do not block installation on unusual hosts.
}

function Initialize-MiniSocConsole {
    try {
        $Host.UI.RawUI.WindowTitle = "MINI-SOC  //  WINDOWS INSTALLER"
    } catch {
        # Keep setup usable in hosts without a writable console title.
    }
}

function Write-MiniSocBanner {
    Write-Host ""
    Write-Host "  __  __ ___ _   _ ___       ____   ___   ____ " -ForegroundColor Cyan
    Write-Host " |  \/  |_ _| \ | |_ _|     / ___| / _ \ / ___|" -ForegroundColor Cyan
    Write-Host " | |\/| || ||  \| || |_____| |    | | | | |    " -ForegroundColor Cyan
    Write-Host " | |  | || || |\  || |_____| |___ | |_| | |___ " -ForegroundColor Cyan
    Write-Host " |_|  |_|___|_| \_|___|      \____|\___/ \____|" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  WINDOWS SECURITY OPERATIONS CENTER  //  SETUP" -ForegroundColor White
    Write-Host "  ------------------------------------------------------------" -ForegroundColor DarkCyan
    Write-Host ""
}

function Write-MiniSocRule {
    Write-Host "  ------------------------------------------------------------" -ForegroundColor DarkCyan
}

function Write-MiniSocStep {
    param(
        [Parameter(Mandatory = $true)][int]$Number,
        [Parameter(Mandatory = $true)][int]$Total,
        [Parameter(Mandatory = $true)][string]$Title
    )

    $safeTotal = [Math]::Max(1, $Total)
    $width = 22
    $filled = [int][Math]::Round($width * ([Math]::Min($Number, $safeTotal) / $safeTotal))
    $bar = ("#" * $filled) + ("-" * ($width - $filled))
    Write-Host ""
    Write-Host ("  [{0}]  STEP {1:D2}/{2:D2}  {3}" -f $bar, $Number, $safeTotal, $Title) -ForegroundColor Cyan
}

function Write-MiniSocStatus {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet("INFO", "OK", "WARN", "FAIL", "DOWNLOAD")]
        [string]$Kind,
        [Parameter(Mandatory = $true)][string]$Message
    )

    switch ($Kind) {
        "INFO"     { $tag = "[INFO]"; $color = "Gray" }
        "OK"       { $tag = "[ OK ]"; $color = "Green" }
        "WARN"     { $tag = "[WARN]"; $color = "Yellow" }
        "FAIL"     { $tag = "[FAIL]"; $color = "Red" }
        "DOWNLOAD" { $tag = "[GET ]"; $color = "Magenta" }
    }
    Write-Host ("  {0} {1}" -f $tag, $Message) -ForegroundColor $color
}

function Write-MiniSocComplete {
    param([string]$Message = "Vorgang abgeschlossen.")
    Write-Host ""
    Write-MiniSocRule
    Write-Host ("  [DONE] {0}" -f $Message) -ForegroundColor Green
    Write-MiniSocRule
    Write-Host ""
}
