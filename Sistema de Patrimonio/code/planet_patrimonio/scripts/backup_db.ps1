param(
    [string]$Source = "c:\Users\MATHEUS\Documents\criação\Sistema de Patrimonio\code\planet_patrimonio\instance\planet_patrimonio.db",
    [string]$BackupDir = "c:\Users\MATHEUS\Documents\criação\Sistema de Patrimonio\backups"
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$dest = Join-Path $BackupDir "planet_patrimonio_$ts.db"
Copy-Item -Path $Source -Destination $dest -Force
Write-Host "Backup criado: $dest"
