<#
.SYNOPSIS
Creates or restores a backup of Stage 3 SQLite databases and artifact storage.

.EXAMPLE
.\scripts\backup_restore_db.ps1 -Action backup -BackupDir .\backups\2026-12-27
.\scripts\backup_restore_db.ps1 -Action restore -BackupDir .\backups\2026-12-27
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("backup", "restore")]
    [string]$Action,
    [Parameter(Mandatory = $true)]
    [string]$BackupDir
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $RepoRoot "data"

if ($Action -eq "backup") {
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    foreach ($db in @("fleet.db", "fl_jobs.db")) {
        $src = Join-Path $DataDir $db
        if (Test-Path $src) {
            Copy-Item $src (Join-Path $BackupDir $db) -Force
            Write-Host "[OK] Backed up $db"
        } else {
            Write-Host "[SKIP] $db not found at $src"
        }
    }
    $artSrc = Join-Path $DataDir "artifacts"
    if (Test-Path $artSrc) {
        Copy-Item $artSrc (Join-Path $BackupDir "artifacts") -Recurse -Force
        Write-Host "[OK] Backed up artifacts/"
    }
    Write-Host "[OK] Backup complete at $BackupDir"
} else {
    if (-not (Test-Path $BackupDir)) {
        throw "Backup directory not found: $BackupDir"
    }
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    foreach ($db in @("fleet.db", "fl_jobs.db")) {
        $src = Join-Path $BackupDir $db
        if (Test-Path $src) {
            Copy-Item $src (Join-Path $DataDir $db) -Force
            Write-Host "[OK] Restored $db"
        }
    }
    $artSrc = Join-Path $BackupDir "artifacts"
    if (Test-Path $artSrc) {
        $artDst = Join-Path $DataDir "artifacts"
        if (Test-Path $artDst) { Remove-Item $artDst -Recurse -Force }
        Copy-Item $artSrc $artDst -Recurse -Force
        Write-Host "[OK] Restored artifacts/"
    }
    Write-Host "[OK] Restore complete from $BackupDir"
}
