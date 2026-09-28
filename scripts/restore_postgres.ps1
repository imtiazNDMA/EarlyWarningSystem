param(
    [Parameter(Mandatory = $true)]
    [string]$Backup,
    [string]$Database = "early_warnings_restore_test"
)

$ErrorActionPreference = "Stop"
$resolved = (Resolve-Path -LiteralPath $Backup).Path
$tempDump = "/tmp/restore.dump"
docker cp $resolved "early-warnings-postgis:$tempDump"
if ($LASTEXITCODE -ne 0) { throw "Failed to copy backup into container." }
docker compose exec -T postgis psql -U early_warnings -d postgres `
    -c "DROP DATABASE IF EXISTS $Database;"
docker compose exec -T postgis psql -U early_warnings -d postgres `
    -c "CREATE DATABASE $Database;"
docker compose exec -T postgis pg_restore -U early_warnings -d $Database `
    --exit-on-error $tempDump
if ($LASTEXITCODE -ne 0) { throw "pg_restore failed." }
docker compose exec -T postgis rm -f $tempDump
"Restore verified in database: $Database"
