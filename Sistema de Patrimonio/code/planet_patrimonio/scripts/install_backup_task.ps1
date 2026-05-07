param(
    [string]$TaskName = "PlanetPatrimonioBackup",
    [string]$Time = "02:00",
    [string]$BackupDir = "",
    [int]$RetentionDays = 14
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "backup_db.ps1"
$argsList = "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" -RetentionDays $RetentionDays"
if (![string]::IsNullOrWhiteSpace($BackupDir)) {
    $argsList += " -BackupDir `"$BackupDir`""
}

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argsList
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Tarefa agendada criada/atualizada: $TaskName ($Time diariamente)"
