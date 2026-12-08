# syntax=docker/dockerfile:1
# athena_db: PostgreSQL for Athena. Official Debian (trixie) image, pinned by
# digest, plus hardened config and an idempotent bootstrap script.
ARG POSTGRES_IMAGE=postgres:18.7-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328
ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

# --- age (https://age-encryption.org) for encrypting backups ---------------
# Official release tarball, verified against a pinned SHA-256 before use.
FROM ${PYTHON_IMAGE} AS age
ARG TARGETARCH=amd64
ARG AGE_VERSION=v1.4.0
ARG AGE_SHA256_AMD64=63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd
ARG AGE_SHA256_ARM64=2d6f8a8c3eb30f365103993601a71fce71e57eeccf6a4c43c42192f899eab436
COPY fetch-age.py /tmp/fetch-age.py
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi \
 && python /tmp/fetch-age.py "$AGE_VERSION" "$TARGETARCH" "$AGE_SHA256_AMD64" "$AGE_SHA256_ARM64" /out

FROM ${POSTGRES_IMAGE}

LABEL org.opencontainers.image.title="athena_db" \
      org.opencontainers.image.description="PostgreSQL database for the Athena case management app" \
      org.opencontainers.image.source="https://github.com/austinsirkin/athena"

COPY --chown=root:root --chmod=0644 conf/postgresql.conf /etc/postgresql/postgresql.conf
COPY --chown=root:root --chmod=0644 conf/pg_hba.conf /etc/postgresql/pg_hba.conf
COPY --chown=root:root --chmod=0755 initdb/ /docker-entrypoint-initdb.d/
COPY --chown=root:root --chmod=0755 athena-entrypoint.sh /usr/local/bin/athena-entrypoint.sh
COPY --chown=root:root --chmod=0755 athena-backup.sh /usr/local/bin/athena-backup.sh
COPY --from=age --chown=root:root --chmod=0755 /out/age /out/age-keygen /usr/local/bin/

# TLS is mandatory: mount tls.crt, tls.key and ca.crt at /etc/athena/tls.
# The superuser stays on the local socket; only athena_app may log in over TCP,
# and only over TLS with a client certificate issued by that CA.
ENV POSTGRES_USER=postgres \
    POSTGRES_DB=postgres \
    POSTGRES_INITDB_ARGS="--encoding=UTF8 --locale-provider=builtin --builtin-locale=C.UTF-8 --data-checksums"

# Run as the unprivileged postgres user (uid/gid 999) from the start.
USER 999:999
EXPOSE 5432

HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=5 \
  CMD ["pg_isready", "-h", "127.0.0.1", "-p", "5432", "-d", "athena_db", "-U", "athena_app"]

ENTRYPOINT ["athena-entrypoint.sh"]
CMD ["postgres", "-c", "config_file=/etc/postgresql/postgresql.conf"]
