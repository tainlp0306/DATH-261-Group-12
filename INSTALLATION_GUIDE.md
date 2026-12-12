# Installation and Reproduction Guide

This guide explains how to install, run, seed, and verify the LingoSphere demo locally.

## Requirements

- Docker Desktop with Docker Compose
- Node.js `20.19+` or `22.12+`
- npm
- Git

## 1. Get the source code

```powershell
git clone <repository-url>
cd DATH-261-Group-12
```

## 2. Configure the local environment

Create a local environment file from the provided template:

```powershell
Copy-Item .env.example .env
```

The default local configuration is suitable for the included Docker Compose setup. Do not commit `.env` or add real secrets to the repository.

## 3. Start the backend and database

From the project root:

```powershell
docker compose up --build -d
```

The Compose setup starts:

- PostgreSQL on port `5432`
- Django backend on port `8000`

Apply migrations:

```powershell
docker compose exec backend python manage.py migrate
```

## 4. Create demo data

Create the standard demo accounts and course data:

```powershell
docker compose exec backend python manage.py seed_demo_data
```

Create the simulated Learning Analytics cohort:

```powershell
docker compose exec backend python manage.py seed_analytics_demo
```

The demo passwords and account names are listed in [DEMO_ACCOUNTS.md](DEMO_ACCOUNTS.md).

To refresh analytics dates before a demonstration, rerun:

```powershell
docker compose exec backend python manage.py seed_analytics_demo
```

This reuses the existing analytics accounts and course while updating the simulated dates. Use `--reset` only when the analytics course and cohort should be deleted and recreated.

## 5. Start the frontend

Open a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

The frontend is available at:

```text
http://localhost:5173
```

The frontend uses `http://localhost:8000/api/auth/` as its default API base URL.

## 6. Verify the installation

Run Django checks:

```powershell
docker compose exec backend python manage.py check
```

Run backend tests:

```powershell
docker compose exec backend python manage.py test lms_core
```

Run frontend lint and build:

```powershell
cd frontend
npm run lint
npm run build
```

Run the browser end-to-end test:

```powershell
cd frontend
npx playwright install chromium
npm run test:e2e
```

The end-to-end test requires the backend and demo data to be running.

## 7. Stop the system

```powershell
docker compose down
```

To remove the local database volume as well:

```powershell
docker compose down -v
```

Use `down -v` only when the local demo database can be deleted.

## Optional integrations

- Google OAuth requires `GOOGLE_OAUTH_CLIENT_ID`.
- Email delivery requires the appropriate SMTP or Mailjet variables.
- Supabase Storage requires the storage bucket, endpoint, region, and access-key variables.

See [EMAIL_SETUP.md](EMAIL_SETUP.md) and [SUPABASE_STORAGE.md](SUPABASE_STORAGE.md) for optional integration setup.
