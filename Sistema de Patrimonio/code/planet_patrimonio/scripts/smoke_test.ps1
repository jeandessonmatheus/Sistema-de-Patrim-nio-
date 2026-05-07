param(
    [string]$BaseUrl = "http://127.0.0.1:5000"
)

$ErrorActionPreference = "Stop"

$health = Invoke-RestMethod -Method GET -Uri "$BaseUrl/healthz"
if ($health.status -ne "ok") {
    throw "Healthz invalido: $($health | ConvertTo-Json -Compress)"
}

$apiHealth = Invoke-RestMethod -Method GET -Uri "$BaseUrl/api/v1/health"
if ($apiHealth.status -ne "ok") {
    throw "API health invalido: $($apiHealth | ConvertTo-Json -Compress)"
}

Write-Host "Smoke test OK em $BaseUrl"
