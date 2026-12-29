$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

if (-not (Test-Path ".env")) {
    throw "Missing .env file. Run .\scripts\up.ps1 first."
}

$envMap = @{}
Get-Content ".env" | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]+)=(.*)$") {
        $envMap[$matches[1].Trim()] = $matches[2].Trim()
    }
}

$baseUrl = "http://localhost:8080"
Write-Host "1/4 Checking frontend and verifying no localhost leak in config..." -ForegroundColor Cyan
$cfg = Invoke-RestMethod -Uri "$baseUrl/config.js" -TimeoutSec 5
if ($cfg -match "localhost|127\.0\.0\.1") {
    throw "Smoke check failed: /config.js contains localhost reference!"
}

Write-Host "2/4 Checking /api/health..." -ForegroundColor Cyan
$health = Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 5
if ($health.status -ne "ok") {
    throw "Smoke check failed: API health returned $($health | ConvertTo-Json -Compress)"
}

Write-Host "3/4 Logging in as fictional creator alice@fictional.edxso.demo..." -ForegroundColor Cyan
$loginBody = @{
    email = "alice@fictional.edxso.demo"
    password = $envMap["DEMO_USER_PASSWORD"]
} | ConvertTo-Json
$login = Invoke-RestMethod -Method Post -Uri "$baseUrl/api/auth/login" -ContentType "application/json" -Body $loginBody

Write-Host "4/4 Submitting idempotent generation job + verifying replay..." -ForegroundColor Cyan
$idemKey = "smoke-" + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$headers = @{
    Authorization = "Bearer $($login.access_token)"
    "Idempotency-Key" = $idemKey
}
$genBody = @{
    product_name = "EDXSO Smart Class Kit"
    target_audience = "K-12 Principals"
    prompt = "Smoke test ad generation for reliability verification."
    simulated_duration_sec = 5
    simulate_fail_times = 0
} | ConvertTo-Json

$first = Invoke-RestMethod -Method Post -Uri "$baseUrl/api/generate" -Headers $headers -ContentType "application/json" -Body $genBody
$second = Invoke-RestMethod -Method Post -Uri "$baseUrl/api/generate" -Headers $headers -ContentType "application/json" -Body $genBody

if ($first.job_id -ne $second.job_id -or -not $second.replayed) {
    throw "Idempotency check failed!"
}

$job = Invoke-RestMethod -Method Get -Uri "$baseUrl/api/jobs/$($first.job_id)" -Headers @{ Authorization = "Bearer $($login.access_token)" }
Write-Host "Smoke check PASSED! job_id=$($first.job_id) status=$($job.status)" -ForegroundColor Green
