# A-share Platform Public Export

This repository is a sanitized public export of the A-share workbench currently deployed at:

- `http://43.134.126.128/ashare/`

## What is included

- `frontend/`: the deployed static frontend bundle currently served by Nginx
- `auth/`: the lightweight auth service source used by the workbench
- `backend/`: the FastAPI backend, SQL migrations, tests, and deployment examples

## What is intentionally excluded

This public export does **not** include any live secrets or private runtime data.

Excluded items include:

- auth runtime secrets such as `auth.env`
- auth user store such as `users.json`
- backend runtime `.env` files
- databases and SQLite files
- Python virtual environments

## Notes

- The frontend source tree was not present on the server in the same place as the deployed site, so this export currently includes the deployed static frontend bundle under `frontend/`.
- The backend contains example environment configuration at `backend/backend/.env.example`.
- Deployment examples are under `backend/deploy/`.

## Suggested layout for local development

- Frontend static bundle: `frontend/`
- Auth service: `auth/auth-server.mjs`
- Backend app: `backend/backend/`

## Security reminder

Before deploying or extending this project elsewhere, create your own:

- auth token secret
- auth user store
- API keys
- database credentials

Do not reuse production secrets from the live server.
