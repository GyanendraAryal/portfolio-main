# Deployment

This guide describes the deployment layout already reflected in the repository: **Vercel** for the React/Vite frontend and **Render** for the Django API. PostgreSQL, Cloudinary, Groq, and Pinecone are managed separately.

## Architecture

```text
Browser → Vercel frontend → Render Django API
                           ├── PostgreSQL
                           ├── Cloudinary (images and resume files)
                           ├── Groq (chat completions)
                           └── Pinecone (resume vectors)
```

The embedding model runs locally in the Django process. Its model files are downloaded from Hugging Face Hub on first use; they are not stored in the repository.

## Before deploying

1. Provision PostgreSQL and copy its connection URL. The backend requires `DATABASE_URL` and has no SQLite fallback.
2. Create a Cloudinary account and collect its cloud name, API key, and API secret.
3. For the assistant, create Groq and Pinecone credentials. Use a Pinecone **dense vector** index with **384 dimensions** and **cosine** metric; its index name must match `PINECONE_INDEX_NAME`.
4. Choose the final frontend and API hostnames. You will need the frontend origin for CORS/CSRF and the API hostname for `ALLOWED_HOSTS`.

Use your hosting provider’s secret/environment settings for credentials. Do not commit `.env` files or put backend secrets in Vercel’s `VITE_*` variables.

## Backend — Render

Create a Render Web Service connected to this repository:

| Setting | Value |
| --- | --- |
| Root directory | `backend` |
| Runtime | Python |
| Python version | `3.13` (from `backend/.python-version`) |
| Build command | `pip install -r requirements.txt && python manage.py collectstatic --noinput` |
| Start command | `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT` |

Add these environment variables to the Render service. Replace every placeholder with the value for your deployment.

| Variable | Required | Setting |
| --- | --- | --- |
| `SECRET_KEY` | Yes | Generate a unique, private Django secret. |
| `DEBUG` | Yes | `False` |
| `ALLOWED_HOSTS` | Yes | API hostname only, e.g. `your-api.onrender.com` (no scheme). |
| `DATABASE_URL` | Yes | Managed PostgreSQL connection URL. |
| `CLOUDINARY_CLOUD_NAME` | Yes | Cloudinary cloud name. |
| `CLOUDINARY_API_KEY` | Yes | Cloudinary API key. |
| `CLOUDINARY_API_SECRET` | Yes | Cloudinary API secret. |
| `CORS_ALLOWED_ORIGINS` | Yes | Frontend origin(s), e.g. `https://your-site.vercel.app`. |
| `CSRF_TRUSTED_ORIGINS` | Yes | Frontend origin(s), including `https://`. |
| `GROQ_API_KEY` | For chat | Groq API key. |
| `GROQ_MODEL` | Optional | Defaults to `openai/gpt-oss-120b`. |
| `PINECONE_API_KEY` | For chat | Pinecone API key. |
| `PINECONE_INDEX_NAME` | For chat | Name of the 384-dimension cosine dense-vector index. |
| `PINECONE_NAMESPACE_PREFIX` | Optional | Namespace prefix; empty by default. Keep consistent with any existing indexed data. |
| `HF_EMBEDDING_MODEL` | Optional | Defaults to `sentence-transformers/all-MiniLM-L6-v2`; it must match the model used for the Pinecone vectors. |
| `HF_TOKEN` | Optional | Hugging Face Hub token, only if authenticated model downloads are needed. |
| `VISITOR_HASH_SECRET` | Yes | Generate a unique random secret for visitor-IP hashing; do not use the development default. |
| `CRON_SECRET` | If using cron | Generate a long random secret and use the same value in the cron service. |
| `AUTO_INDEX_ON_UPLOAD` | Optional | Defaults to `True`; controls immediate post-upload indexing. |

`CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` accept comma-separated origins. Add each production or custom frontend origin explicitly; do not use a wildcard. Keep trailing slashes off the origins. `DATABASE_URL` is configured for SSL automatically when `DEBUG=False`.

`HF_API_TOKEN` appears in the example environment file but is not consumed by the current local embedder. The embedder downloads model files from Hugging Face Hub and performs inference locally; it does not use a hosted inference API. If authenticated Hub downloads are needed, configure Hugging Face Hub’s supported `HF_TOKEN` environment variable separately.

Optional tuning variables and their current defaults:

| Variable | Default |
| --- | --- |
| `CHAT_SIMILARITY_THRESHOLD` | `0.30` |
| `CHAT_TOP_K` | `5` |
| `CHAT_RATE_LIMIT_DAILY` | `15` |
| `CHAT_RATE_LIMIT_BURST` | `5` |
| `RESPONSE_CACHE_TTL` | `3600` seconds |
| `RESUME_INDEX_STALE_MINUTES` | `10` |

### Migrations and admin account

Run migrations after the Render service has its database and environment variables:

```bash
python manage.py migrate
python manage.py createsuperuser
```

Run these from the Render Shell, or configure `python manage.py migrate` as a pre-deploy command if your Render plan supports it. Create an admin user only once per database.

Django static files are collected during the build and served by WhiteNoise. User-uploaded media is stored in Cloudinary, not on Render’s ephemeral filesystem.

## Frontend — Vercel

Create a Vercel project from this repository:

| Setting | Value |
| --- | --- |
| Root directory | `client` |
| Framework preset | Vite |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |

`client/vercel.json` rewrites frontend routes to `index.html`, so direct links and refreshes on client-side routes continue to work.

Set these Vercel environment variables for the appropriate deployment environments:

| Variable | Value |
| --- | --- |
| `VITE_API_URL` | `https://your-api.onrender.com/api` |
| `VITE_DJANGO_ADMIN_URL` | `https://your-api.onrender.com/admin` |

Vite embeds `VITE_*` values into the public build. These values must not contain secrets. Redeploy after changing them.

## Resume indexing

Resume uploads enqueue durable database jobs. The backend may start an immediate background run after upload, but a separate scheduled retry is recommended for jobs left pending after a restart.

Configure a scheduler such as cron-job.org to send a **POST** request every minute to:

```text
https://your-api.onrender.com/api/cron/resume-index/
```

Add this request header:

```text
Authorization: Bearer <same-value-as-CRON_SECRET>
```

Keep the cron secret private in both Render and the scheduler. The endpoint processes a pending job; it returns an error if `CRON_SECRET` is unset or the authorization header is invalid.

To index or recover jobs manually from the backend shell:

```bash
python manage.py index_resume --all
python manage.py index_resume --all --recover-stale
```

The first assistant embedding request may take longer while the model downloads and initializes. Ensure the backend instance has sufficient memory and outbound access to Hugging Face Hub, Groq, and Pinecone.

## Post-deployment checks

1. Open `https://your-api.onrender.com/health/`; expect `{"status":"ok"}`.
2. Open `https://your-api.onrender.com/api/schema/swagger-ui/` to confirm the API is reachable.
3. Load the Vercel site and check that profile, images, services, and skills load. If browser requests are blocked, verify the frontend origin in both CORS and CSRF settings.
4. Sign in to the frontend admin dashboard and Django admin. Upload a resume and confirm its indexing job completes.
5. Test the chat only after Groq, Pinecone, and the matching vector index are configured.
