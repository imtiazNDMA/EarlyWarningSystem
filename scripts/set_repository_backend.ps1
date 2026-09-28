param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("postgres", "mongodb")]
    [string]$Backend,
    [int]$Port = 5001,
    [switch]$NoRestart
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path $PSScriptRoot -Parent
$envPath = Join-Path $projectRoot ".env"
$waitress = Join-Path $projectRoot ".venv\Scripts\waitress-serve.exe"
$expectedRepository = if ($Backend -eq "postgres") {
    "PostgresRepository"
} else {
    "MongoRepository"
}

if (-not (Test-Path -LiteralPath $envPath)) {
    throw ".env does not exist at $envPath"
}

if ($Backend -eq "postgres") {
    docker compose exec -T postgis pg_isready -U early_warnings -d early_warnings
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL is not ready." }
    & (Join-Path $PSScriptRoot "migrate_postgres.ps1") -Command status | Out-Host
}

$original = [IO.File]::ReadAllText($envPath)
if ($original -notmatch "(?m)^REPOSITORY_BACKEND=(mongodb|postgres)$") {
    throw "REPOSITORY_BACKEND is missing or invalid in .env"
}
$updated = [regex]::Replace(
    $original,
    "(?m)^REPOSITORY_BACKEND=(mongodb|postgres)$",
    "REPOSITORY_BACKEND=$Backend"
)
[IO.File]::WriteAllText($envPath, $updated, [Text.UTF8Encoding]::new($false))

if ($NoRestart) {
    "Configured REPOSITORY_BACKEND=$Backend (restart skipped)."
    exit 0
}

try {
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
    Start-Sleep -Seconds 1
    $process = Start-Process -FilePath $waitress `
        -ArgumentList "--listen=0.0.0.0:$Port", "wsgi:app" `
        -WorkingDirectory $projectRoot -PassThru
    $deadline = (Get-Date).AddSeconds(30)
    $health = $null
    do {
        Start-Sleep -Seconds 2
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" `
                -TimeoutSec 5
        } catch {
            $health = $null
        }
    } while (-not $health -and (Get-Date) -lt $deadline)

    if (-not $health) { throw "Waitress did not become healthy." }
    $message = $health.checks.database_status.message
    if ($health.status -ne "healthy" -or $message -notmatch $expectedRepository) {
        throw "Repository health mismatch: $message"
    }
    "Cutover complete: $message (Waitress PID $($process.Id))."
} catch {
    [IO.File]::WriteAllText($envPath, $original, [Text.UTF8Encoding]::new($false))
    throw "Cutover failed and .env was restored: $($_.Exception.Message)"
}
