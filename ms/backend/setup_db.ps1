param(
  [string]$MysqlHost = "127.0.0.1",
  [int]$MysqlPort = 3306,
  [string]$MysqlUser = "root",
  [string]$SchemaFile = "$(Resolve-Path (Join-Path $PSScriptRoot "..\\..\\db_construction.sql"))"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $SchemaFile)) {
  Write-Host "Schema file not found: $SchemaFile" -ForegroundColor Red
  exit 1
}

if (-not (Get-Command mysql -ErrorAction SilentlyContinue)) {
  Write-Host "mysql CLI not found in PATH." -ForegroundColor Yellow
  Write-Host "Install MySQL or add mysql.exe to PATH, then re-run this script."
  exit 1
}

Write-Host "Importing schema into MySQL..." -ForegroundColor Cyan
Write-Host "Host: $MysqlHost  Port: $MysqlPort  User: $MysqlUser"
Write-Host "Schema: $SchemaFile"
Write-Host ""
Write-Host "You may be prompted for the MySQL password." -ForegroundColor DarkGray

& mysql "--host=$MysqlHost" "--port=$MysqlPort" "--user=$MysqlUser" -p < $SchemaFile

if ($LASTEXITCODE -ne 0) {
  Write-Host "Schema import failed." -ForegroundColor Red
  exit $LASTEXITCODE
}

Write-Host ""
Write-Host "Schema import completed." -ForegroundColor Green
Write-Host "Next: set DB_PASSWORD in ms/backend/.env and restart the Flask server." -ForegroundColor Green
