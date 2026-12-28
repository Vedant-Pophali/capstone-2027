# Stage 3 Local Deployment Guide

## Prerequisites
- Docker & Docker Compose (recommended for running `fl-service` with real `flwr` + `torch` alongside `fleet-manager`).
- Copy `.env.example` to `.env` and set strong values for `JWT_SECRET`, `DEFAULT_ADMIN_PASSWORD`, and `AUDIT_DB_PASSWORD`.

## Docker Compose Stack
```powershell
Copy-Item .env.example .env
# Edit .env with unique local values
docker compose up --build
```

Services started:
- `audit-db` (PostgreSQL 15)
- `audit-logger` (`http://127.0.0.1:8080`)
- `fl-service` (`http://127.0.0.1:8085`) — shares `./data:/app/data`
- `fleet-manager` (`http://localhost:8081`) — shares `./data:/app/data` and `/var/run/docker.sock`
- `dashboard-client` (`http://localhost:5173`)

## Health Checks
```powershell
curl http://localhost:8081/api/ops/health
curl http://localhost:8081/api/ops/readiness
curl http://127.0.0.1:8085/api/fl/health
```

## Production Profile Note
To target PostgreSQL instead of SQLite on `fleet-manager`, set:
```powershell
$env:SPRING_PROFILES_ACTIVE="postgres"
$env:SPRING_DATASOURCE_URL="jdbc:postgresql://host:5432/fleetdb"
$env:SPRING_DATASOURCE_USERNAME="fleet"
$env:SPRING_DATASOURCE_PASSWORD="<secret>"
```

## Backup & Shutdown
```powershell
.\scripts\backup_restore_db.ps1 -Action backup -BackupDir .\backups\latest
docker compose down
```
