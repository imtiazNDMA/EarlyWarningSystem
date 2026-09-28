param(
    [string]$OutputDirectory = "backups"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path $PSScriptRoot -Parent
$directory = Join-Path $projectRoot $OutputDirectory
New-Item -ItemType Directory -Path $directory -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$dump = Join-Path $directory "early-warnings-$stamp.dump"
$tempDump = "/tmp/early-warnings-$stamp.dump"

docker compose exec -T postgis pg_dump -U early_warnings -d early_warnings `
    --format=custom --file=$tempDump
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed." }
docker cp "early-warnings-postgis:$tempDump" $dump
if ($LASTEXITCODE -ne 0) { throw "Failed to copy backup from container." }
docker compose exec -T postgis rm -f $tempDump
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $dump).Hash.ToLower()
$manifest = "$dump.sha256"
"$hash  $([IO.Path]::GetFileName($dump))" | Set-Content -LiteralPath $manifest
"Backup: $dump"
"SHA-256: $hash"
