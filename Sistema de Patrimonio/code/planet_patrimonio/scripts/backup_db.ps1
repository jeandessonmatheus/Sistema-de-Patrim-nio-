param(
    [string]$DatabaseUrl = $env:DATABASE_URL,
    [string]$BackupDir = $env:BACKUP_DIR,
    [int]$RetentionDays = 14
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
if ([string]::IsNullOrWhiteSpace($DatabaseUrl)) {
    $DatabaseUrl = "sqlite:///planet_patrimonio.db"
}
if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $ProjectRoot "backups"
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"

if ($DatabaseUrl.StartsWith("sqlite:///")) {
    $rawPath = $DatabaseUrl.Substring("sqlite:///".Length)
    if ([System.IO.Path]::IsPathRooted($rawPath)) {
        $source = $rawPath
    } else {
        $source = Join-Path $ProjectRoot $rawPath
    }
    if (!(Test-Path $source)) {
        $instanceCandidate = Join-Path (Join-Path $ProjectRoot "instance") (Split-Path $rawPath -Leaf)
        if (Test-Path $instanceCandidate) {
            $source = $instanceCandidate
        }
    }
    if (!(Test-Path $source)) {
        throw "Banco SQLite nao encontrado: $source"
    }
    $destination = Join-Path $BackupDir "planet_patrimonio_$timestamp.db"
    Copy-Item -Path $source -Destination $destination -Force
    Write-Host "Backup SQLite criado: $destination"
} elseif ($DatabaseUrl.StartsWith("postgresql://") -or $DatabaseUrl.StartsWith("postgresql+psycopg://")) {
    $pgDump = Get-Command pg_dump -ErrorAction SilentlyContinue
    if (!$pgDump) {
        throw "pg_dump nao encontrado no PATH. Instale o cliente PostgreSQL no servidor."
    }
    $destination = Join-Path $BackupDir "planet_patrimonio_$timestamp.dump"
    & $pgDump.Source --format=custom --file=$destination $DatabaseUrl
    Write-Host "Backup PostgreSQL criado: $destination"
} else {
    throw "DATABASE_URL nao suportado para backup: $DatabaseUrl"
}

if ($RetentionDays -gt 0) {
    Get-ChildItem -Path $BackupDir -File |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$RetentionDays) } |
        Remove-Item -Force
}
