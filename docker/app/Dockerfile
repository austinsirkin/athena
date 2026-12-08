# syntax=docker/dockerfile:1
# athena_app: Django + DRF API and the built React UI, served by Gunicorn.
# Build from the repository root:  docker build -f docker/app/Dockerfile .

ARG NODE_IMAGE=node:24-trixie-slim@sha256:83079001d4ca6bf276035aa1c7b819b9542fc87a858a4fdc52ccc014bbf92143
ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

# --- 1. Frontend: install exact lockfile deps, type-check, test, build ------
FROM ${NODE_IMAGE} AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
# Optional build secret "extra_ca": a PEM bundle for networks that intercept
# TLS (corporate proxies). Never baked into a layer. Default builds ignore it.
RUN --mount=type=cache,target=/root/.npm \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi \
 && npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2. Python dependencies into an isolated virtualenv --------------------
FROM ${PYTHON_IMAGE} AS python-deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_COMPILE=0
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY backend/requirements/prod.txt /tmp/prod.txt
# --require-hashes: every wheel is verified against the lockfile.
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi \
 && pip install --require-hashes --only-binary=:all: -r /tmp/prod.txt

# --- 3. Runtime image -------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
ARG ATHENA_VERSION=0.1.0
LABEL org.opencontainers.image.title="athena_app" \
      org.opencontainers.image.description="Athena case management web app (Django, DRF, React)" \
      org.opencontainers.image.version="${ATHENA_VERSION}" \
      org.opencontainers.image.source="https://github.com/austinsirkin/athena"

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=athena.settings.production \
    ATHENA_FRONTEND_DIST=/app/frontend_dist \
    DJANGO_STATIC_ROOT=/app/staticfiles \
    DJANGO_MEDIA_ROOT=/app/media \
    ATHENA_VERSION=${ATHENA_VERSION}

# HTTPS only: mount the certificate and key (e.g. at /etc/athena/https) and
# set GUNICORN_CERTFILE / GUNICORN_KEYFILE. Database TLS files are passed via
# POSTGRES_SSLROOTCERT / POSTGRES_SSLCERT / POSTGRES_SSLKEY.

# Unprivileged, fixed uid/gid so Kubernetes can enforce runAsNonRoot.
RUN groupadd --system --gid 10001 athena \
 && useradd --system --uid 10001 --gid athena --no-create-home --shell /usr/sbin/nologin athena

WORKDIR /app
COPY --from=python-deps /opt/venv /opt/venv
COPY --chown=root:root backend/ /app/
COPY --from=frontend --chown=root:root /src/dist /app/frontend_dist

# Collect static assets at build time (needs settings to import, not a DB).
RUN DJANGO_SETTINGS_MODULE=athena.settings.development \
    POSTGRES_HOST=unused POSTGRES_DB=unused POSTGRES_USER=unused POSTGRES_PASSWORD=unused \
    POSTGRES_SSLMODE=disable \
    python manage.py collectstatic --noinput --verbosity 0 \
 && python -m compileall -q /app \
 && mkdir -p /app/media && chown athena:athena /app/media

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["python", "/app/healthcheck.py"]

CMD ["gunicorn", "--config", "/app/gunicorn.conf.py", "athena.wsgi:application"]

# --- 4. Test image: runtime + dev tools, runs pytest against Postgres -------
FROM runtime AS test
USER root
COPY backend/requirements/dev.txt /tmp/dev.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi \
 && pip install --require-hashes --only-binary=:all: -r /tmp/dev.txt
USER 10001:10001
ENV DJANGO_SETTINGS_MODULE=athena.settings.test
CMD ["pytest", "-p", "no:cacheprovider", "-q"]

# --- 5. Default target: the production runtime -----------------------------
FROM runtime AS app
