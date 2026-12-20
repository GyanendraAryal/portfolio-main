# Personal Portfolio

A full-stack portfolio site with a React frontend, Django REST API, editable portfolio content, and a resume assistant.

## What’s inside

- **Portfolio frontend:** responsive React app built with Vite and Tailwind CSS.
- **Content API and admin:** Django REST Framework serves profile, work, skills, services, images, resumes, and contact endpoints. Content and uploads can be managed through the admin tools.
- **Media:** Cloudinary stores portfolio images and resume files.
- **Resume assistant:** LangGraph/LangChain retrieves resume chunks from a dense-vector Pinecone index and generates answers with Groq. Embeddings use the local `sentence-transformers/all-MiniLM-L6-v2` model (384 dimensions); the first embedding request downloads the model from Hugging Face Hub.
- **Database:** PostgreSQL. The backend requires a `DATABASE_URL`; there is no SQLite fallback.

## Technology

| Area | Technologies |
| --- | --- |
| Frontend | React, React Router, Vite, Tailwind CSS |
| Backend | Python 3.13, Django, Django REST Framework |
| Database and media | PostgreSQL, Cloudinary |
| Resume assistant | LangGraph, Groq, Sentence Transformers, Pinecone |
| Deployment | Vercel (frontend), Render (backend) |

## Repository layout

```text
backend/       Django project, API, admin, migrations, requirements
client/        React/Vite application
scripts/       Resume indexing helper
deployment.md  Production deployment guide
```

## Requirements

- Python **3.13** (`backend/.python-version`)
- Node.js **20.19+** or **22.12+** (Vite 8 requirement)
- A PostgreSQL database
- Cloudinary credentials for the backend

Groq and Pinecone credentials are needed to use the resume assistant. See [Deployment](#deployment) for production setup.

## Run locally

### 1. Configure and install the backend

From the repository root:

```bash
cd backend
cp .env.example .env
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows, activate the environment with `.venv\Scripts\activate`.

Edit `backend/.env` and set at least:

```dotenv
SECRET_KEY=<a-random-django-secret>
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=postgresql://<user>:<password>@127.0.0.1:5432/<database>
CLOUDINARY_CLOUD_NAME=<cloud-name>
CLOUDINARY_API_KEY=<api-key>
CLOUDINARY_API_SECRET=<api-secret>
CORS_ALLOWED_ORIGINS=http://localhost:5173
CSRF_TRUSTED_ORIGINS=http://localhost:5173
```

The Cloudinary variables and `DATABASE_URL` are required for Django to start. For the assistant, also configure `GROQ_API_KEY`, `PINECONE_API_KEY`, and `PINECONE_INDEX_NAME`. The Pinecone index must use dense vectors with **384 dimensions** and the **cosine** metric to match the configured embedding model.

Create the schema and, if you need the admin tools, an admin user:

```bash
python manage.py migrate
python manage.py createsuperuser
```

Start the API:

```bash
python manage.py runserver 127.0.0.1:8000
```

### 2. Configure and run the frontend

In another terminal, from the repository root:

```bash
cd client
cp .env.example .env
npm ci
npm run dev
```

The local frontend uses `http://127.0.0.1:8000/api` by default. Override it in `client/.env` with `VITE_API_URL` if needed. `VITE_DJANGO_ADMIN_URL` optionally sets the backend Django admin URL.

| Service | Local URL |
| --- | --- |
| Portfolio | <http://localhost:5173> |
| API health | <http://127.0.0.1:8000/health/> |
| Django admin | <http://127.0.0.1:8000/admin/> |
| React admin dashboard | <http://localhost:5173/admin/login> |
| API schema / Swagger UI | <http://127.0.0.1:8000/api/schema/swagger-ui/> |

## Portfolio content and API

Manage profile, work, skills, and services through Django admin. The public API includes:

| Endpoint | Purpose |
| --- | --- |
| `GET /api/work/` | Portfolio projects |
| `GET /api/work/profile/` | Profile, contact, and social links |
| `GET /api/work/services/` | Services |
| `GET /api/work/skills/` | Skill categories |
| `/api/images/` | Portfolio images |
| `/api/resume/` | Active resume |
| `POST /api/contact/` | Submit a contact message |
| `POST /api/chat/` | Ask the resume assistant |
| `/api/schema/swagger-ui/` | Interactive API documentation |

The Vercel rewrite in `client/vercel.json` supports direct navigation to frontend routes such as `/contact` and `/admin/resume`.

## Resume assistant and indexing

The assistant requires a Groq API key and a Pinecone vector index configured for the same 384-dimensional cosine embeddings. The model loads locally on first use; it does not call a paid Hugging Face inference endpoint.

Uploading a resume queues an indexing job. To process pending jobs manually from `backend/`:

```bash
python manage.py index_resume --all
```

Or, with the backend environment active, run `python scripts/ingest.py` from the repository root. Production deployments should configure the protected cron endpoint described in [deployment.md](deployment.md) so pending jobs can be retried after worker restarts.

## Checks

Run backend tests:

```bash
cd backend
python manage.py test
```

Run frontend tests, lint, and production build:

```bash
cd client
npm test
npm run lint
npm run build
```

## Deployment

See [deployment.md](deployment.md) for the Vercel, Render, database, environment-variable, CORS, and resume-indexing settings.

## Security

- Keep real credentials in ignored `.env` files locally and in your hosting provider’s secret environment settings.
- Never put backend credentials in `client/.env`; Vite variables prefixed with `VITE_` are included in the public frontend bundle.
- Use a unique production `SECRET_KEY`, `VISITOR_HASH_SECRET`, and `CRON_SECRET`.
