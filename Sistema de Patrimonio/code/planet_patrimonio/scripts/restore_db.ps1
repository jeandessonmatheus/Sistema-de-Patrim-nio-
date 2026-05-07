param(
    [Parameter(Mandatory=$true)][string]$BackupFile,
    [string]$Target = "c:\Users\MATHEUS\Documents\criação\Sistema de Patrimonio\code\planet_patrimonio\instance\planet_patrimonio.db"
)

$ErrorActionPreference = "Stop"
if (!(Test-Path $BackupFile)) {
    throw "Backup nao encontrado: $BackupFile"
}
Copy-Item -Path $BackupFile -Destination $Target -Force
Write-Host "Restore concluido em: $Target"
