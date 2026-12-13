$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot ".env"

if (-not (Test-Path -LiteralPath $envFile)) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ".env.example") -Destination $envFile
    Write-Host "Created $envFile"
    Write-Host "Open that file in VS Code, replace the placeholder values, save it, then run this command again."
    exit 1
}

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python was not found. Install Python or add it to PATH, then try again."
}

foreach ($name in @(
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "SMTP_FROM_EMAIL",
    "CONTACT_EMAIL",
    "APP_BASE_URL",
    "GOOGLE_CLIENT_ID"
)) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}

Push-Location $PSScriptRoot
try {
    & python .\server.py
}
finally {
    Pop-Location
}
