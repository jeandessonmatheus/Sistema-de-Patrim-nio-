param(
    [Parameter(Mandatory=$true)][string]$BackupFile,
    [string]$DatabaseUrl = $env:DATABASE_URL
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
if ([string]::IsNullOrWhiteSpace($DatabaseUrl)) {
    $DatabaseUrl = "sqlite:///planet_patrimonio.db"
}
if (!(Test-Path $BackupFile)) {
    throw "Backup nao encontrado: $BackupFile"
}

if ($DatabaseUrl.StartsWith("sqlite:///")) {
    $rawPath = $DatabaseUrl.Substring("sqlite:///".Length)
    if ([System.IO.Path]::IsPathRooted($rawPath)) {
        $target = $rawPath
    } else {
        $target = Join-Path $ProjectRoot $rawPath
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
    Copy-Item -Path $BackupFile -Destination $target -Force
    Write-Host "Restore SQLite concluido em: $target"
} elseif ($DatabaseUrl.StartsWith("postgresql://") -or $DatabaseUrl.StartsWith("postgresql+psycopg://")) {
    $pgRestore = Get-Command pg_restore -ErrorAction SilentlyContinue
    if (!$pgRestore) {
        throw "pg_restore nao encontrado no PATH. Instale o cliente PostgreSQL no servidor."
    }
    & $pgRestore.Source --clean --if-exists --dbname=$DatabaseUrl $BackupFile
    Write-Host "Restore PostgreSQL concluido."
} else {
    throw "DATABASE_URL nao suportado para restore: $DatabaseUrl"
}
