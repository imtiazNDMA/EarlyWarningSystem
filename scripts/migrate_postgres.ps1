param(
    [ValidateSet("up", "down", "status")]
    [string]$Command = "up",
    [string]$Database = "early_warnings",
    [string]$User = "early_warnings"
)

$ErrorActionPreference = "Stop"
$migrationDirectory = Join-Path $PSScriptRoot "..\database\migrations"
$files = Get-ChildItem -LiteralPath $migrationDirectory -Filter "*.sql" | Sort-Object Name

function Invoke-Psql([string]$Sql) {
    $Sql | docker compose exec -T postgis psql -v ON_ERROR_STOP=1 -U $User -d $Database
    if ($LASTEXITCODE -ne 0) {
        throw "PostgreSQL migration command failed."
    }
}

Invoke-Psql @"
CREATE TABLE IF NOT EXISTS schema_migrations (
    version text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"@

$applied = @(
    docker compose exec -T postgis psql -At -U $User -d $Database `
        -c "SELECT version FROM schema_migrations ORDER BY version;"
)

if ($Command -eq "status") {
    foreach ($file in $files) {
        $version = $file.BaseName.Split("_")[0]
        $state = if ($applied -contains $version) { "applied" } else { "pending" }
        "$version`t$state`t$($file.Name)"
    }
    exit 0
}

if ($Command -eq "up") {
    foreach ($file in $files) {
        $version = $file.BaseName.Split("_")[0]
        if ($applied -contains $version) { continue }
        $content = Get-Content -LiteralPath $file.FullName -Raw
        $up = ($content -split "-- migrate:down", 2)[0] -replace "-- migrate:up", ""
        Invoke-Psql "BEGIN; $up INSERT INTO schema_migrations(version) VALUES ('$version'); COMMIT;"
    }
    exit 0
}

$file = $files | Where-Object {
    $applied -contains $_.BaseName.Split("_")[0]
} | Select-Object -Last 1
if (-not $file) { exit 0 }
$version = $file.BaseName.Split("_")[0]
$content = Get-Content -LiteralPath $file.FullName -Raw
$down = ($content -split "-- migrate:down", 2)[1]
Invoke-Psql "BEGIN; $down DELETE FROM schema_migrations WHERE version = '$version'; COMMIT;"
