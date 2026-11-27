# WMS API

Django REST Framework API for warehouse locations, pallet operations, shuttle telemetry, audit summaries, and role-managed users.

## Local development

### Windows PowerShell

```powershell
cd D:\Samarth\IITB\wms-project\wms-api
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Edit `.env` before starting the app. Set `DJANGO_DEBUG=true` for local development, replace `DJANGO_SECRET_KEY` with a local random value, and set all three `EVAL_*_PASSWORD` variables. Demo usernames default to `demo_admin`, `demo_auditor`, and `demo_technician`. `seed_demo` stops with a clear error if any demo password is missing. Keep `.env` untracked; `.gitignore` excludes it.

```powershell
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000
```

In another PowerShell session with the virtual environment active:

```powershell
python manage.py test warehouse
```

### Linux or macOS

```sh
cd wms-api
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
${EDITOR:-vi} .env
```

Set the local values described above, then run:

```sh
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000
```

Run the backend tests with `python manage.py test warehouse`.

## API reference

Application endpoints are mounted under `/api/`, except for the root `/health/` readiness check. JWT bearer authentication is used unless a route is marked public. Role checks require an active account.

| Endpoint | Method | Access |
|---|---|---|
| `/health/` | `GET` | Public readiness check |
| `/api/auth/login/` | `POST` | Public; returns access and refresh tokens plus the user profile |
| `/api/auth/refresh/` | `POST` | Public route; requires a valid refresh token |
| `/api/auth/me/` | `GET` | Any authenticated active role |
| `/api/warehouse/` | `GET` | Any authenticated active role; returns all 25 locations and the live storage summary |
| `/api/warehouse/load/` | `POST` | `ADMIN`, `TECHNICIAN`; load a pallet into a free storage slot |
| `/api/warehouse/unload/` | `POST` | `ADMIN`, `TECHNICIAN`; remove a pallet from a storage slot |
| `/api/shuttle/` | `GET` | Any authenticated active role |
| `/api/auditor/dashboard/` | `GET` | `ADMIN`, `AUDITOR` |
| `/api/users/` | `GET`, `POST` | `ADMIN`; list or create users |
| `/api/users/<id>/` | `PATCH`, `DELETE` | `ADMIN`; update role, active state, or password, or delete an account |

The backend is the authorization source of truth: hidden frontend links do not grant or deny API access. Errors use a JSON error envelope. User list responses omit password hashes. An administrator cannot demote, deactivate, or delete their own account.

## Production deployment

Use a managed PostgreSQL database for a multi-process deployment. The application accepts `DATABASE_URL`; `SQLITE_PATH`, when set, takes precedence and should be unset for PostgreSQL deployments. Set deployment values through the hosting platform's secret/environment manager:

- `DJANGO_SECRET_KEY`: a generated, private value. Django refuses to start with `DJANGO_DEBUG=false` if this is missing.
- `DJANGO_DEBUG=false`
- `DJANGO_ALLOWED_HOSTS`: comma-separated production API hostnames.
- `CORS_ALLOWED_ORIGINS`: comma-separated, exact frontend origins, including scheme.
- `DATABASE_URL`: PostgreSQL connection URL.

From the `wms-api` directory, apply migrations and collect static files before starting Gunicorn:

```sh
python manage.py migrate --noinput
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000}
```

WhiteNoise serves collected static assets. Do not use Django's development server in production. Run `python manage.py seed_demo` only when demo/evaluation accounts are intended; supply all six `EVAL_*_USERNAME` and `EVAL_*_PASSWORD` values securely. Never use the `.env.example` placeholders as deployment credentials.

## Evaluation and repository hygiene

`evaluation.json` is valid JSON and configures `setup_commands` as `python manage.py seed_demo` with `ready_path` `/health/`. Its environment template sets debug mode, local allowed hosts, and the evaluator-provided UI origin.

The tracked-file audit found no `.env` or `db.sqlite3`. `.env.example` contains replacement placeholders only; demo passwords are read from the environment. There are no tracked production or hosted credentials. `settings.py` retains Django's explicitly `django-insecure` local-only fallback when `DJANGO_DEBUG=true`; with `DJANGO_DEBUG=false`, a missing `DJANGO_SECRET_KEY` is a startup error. Test fixtures may contain synthetic credentials and must never be reused outside tests.
