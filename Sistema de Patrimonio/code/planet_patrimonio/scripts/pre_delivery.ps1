param(
    [switch]$SkipAndroid
)

$ErrorActionPreference = "Stop"
$BackendRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$RepoCodeRoot = Resolve-Path (Join-Path $BackendRoot "..")

Push-Location $BackendRoot
try {
    python -m pytest tests -q
} finally {
    Pop-Location
}

if (!$SkipAndroid) {
    $AndroidRoot = Join-Path $RepoCodeRoot "planet_patrimonio_android"
    if (Test-Path $AndroidRoot) {
        Push-Location $AndroidRoot
        try {
            .\gradlew.bat :app:assembleDebug
        } finally {
            Pop-Location
        }
    }
}
