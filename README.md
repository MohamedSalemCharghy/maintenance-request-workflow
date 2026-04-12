# Maintenance Request & Workflow Tracker

Production-style maintenance ticketing app for equipment support, coordination, and response-time visibility.

## Overview

This project digitizes the maintenance-request lifecycle from issue submission to completion. It gives operations and maintenance teams a structured way to log equipment problems, assign ownership, track workflow state, and review performance metrics such as response time and downtime.

## Business Problem

Maintenance work often starts in phone calls, chat messages, or handwritten notes. That creates gaps in ownership, poor visibility, and weak follow-up. Teams struggle to answer:

- What is currently broken?
- Who owns the ticket?
- How long did it take to respond?
- Which equipment causes the most downtime?

This app turns that informal process into a trackable workflow with clear state changes and measurable service performance.

## What The Application Does

- Creates maintenance tickets with equipment, issue type, priority, and requested date
- Tracks workflow state from open to assigned to in progress to completed
- Records technician assignment, spare-parts notes, and status changes
- Calculates operational metrics such as downtime and first-response behavior
- Preserves ticket and event history with audit-friendly updates

## Tech Stack

- Python
- Streamlit
- Pandas
- Plotly
- SQLAlchemy
- SQLite or PostgreSQL
- Docker, nginx, GitHub Actions

## Architecture Highlights

- Database-backed ticket state management with migration support
- Audit logging and role-aware access control paths
- Environment-driven configuration with file-based secrets
- Healthcheck, backup, and restore tooling through `ops.py`
- Reverse-proxy deployment assets included per repo

## Architecture Diagram

```mermaid
flowchart LR
    A["Requester / Operator"] --> B["Maintenance Workflow App"]
    B --> C["Ticket & Event Database"]
    B --> D["Workflow State Logic"]
    C --> E["Downtime & Response KPIs"]
    D --> F["Assignment / Completion Tracking"]
    B --> G["Audit Log"]
```

## Why This Is A Strong Portfolio Project

- Shows workflow design instead of only analytics or forms
- Demonstrates understanding of maintenance operations, downtime reduction, and coordination between teams
- Reflects production-minded thinking through auth hooks, deploy assets, backups, and CI
- Fits well for industrial software, internal tools, reliability, and operations roles

## Portfolio Screenshots

![Maintenance workflow dashboard](assets/ticket-dashboard.png)

Additional capture ideas are listed in [assets/README.md](assets/README.md).

## Run Locally

```bash
pip install -r requirements.txt
python3 ops.py migrate
streamlit run app.py
```

## Test

```bash
pip install -r requirements-dev.txt
python3 -m pytest -q
```

## Deploy

```bash
mkdir -p secrets backups logs
cp .env.example .env
docker compose up --build
```

## Operations

```bash
python3 ops.py healthcheck
python3 ops.py backup --output-dir backups
python3 ops.py restore --input backups/<backup-file>
```

## Repo Includes

- `app.py` for the maintenance workflow UI
- `ops.py` for migrations, healthchecks, backup, and restore
- `.github/workflows/ci.yml` for CI validation
- `docker-compose.yml` for app, database, and nginx services
- `secrets/README.md` for secret-file setup

## Production Notes

- Use `APP_ADMIN_PASSWORD_FILE` and `DATABASE_URL_FILE` with mounted secret files from `secrets/`
- The repo includes CI, nginx reverse-proxy config, Docker Compose, healthchecks, and backup tooling
- Set `APP_TRUSTED_AUTH_HEADER` if you want enterprise SSO behind a trusted reverse proxy

## Still Missing For Live Rollout

- Deployment target and real PostgreSQL secrets: provision the actual host or cluster, then replace the example secret files with production values
- TLS and domain: terminate HTTPS at nginx or a managed ingress and attach a real company DNS name
- Enterprise SSO wiring: connect `APP_TRUSTED_AUTH_*` to your IdP gateway if you want Azure AD, Okta, Keycloak, or another SSO provider
- Monitoring and alerting: ship logs externally and send failed healthchecks or exception spikes to your alerting channel
- Scheduled backups and restore drills: automate `python3 ops.py backup`, store artifacts off-host, and rehearse recovery on staging
- Automatic deployment: add a deploy stage to `.github/workflows/ci.yml` for your real environment
- Notifications and SLA rules: add email, Teams, or Slack notifications plus breach timers for overdue tickets
- CMMS and spare-parts integration: connect the tracker to your maintenance system so equipment IDs, technicians, and parts reservations stay in sync
