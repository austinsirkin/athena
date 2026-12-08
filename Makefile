# Athena: build, test and run the platform locally on kind.
# `make help` lists targets.

SHELL := /usr/bin/env bash
.SHELLFLAGS := -Eeuo pipefail -c
.DEFAULT_GOAL := help

VERSION        ?= 0.1.0
APP_IMAGE      ?= athena_app:$(VERSION)
DB_IMAGE       ?= athena_db:$(VERSION)
CLUSTER        ?= athena
NAMESPACE      ?= athena
OVERLAY        ?= infra/k8s/overlays/local
KIND_CONFIG    ?= infra/kind/cluster.yaml
KIND_SECRETS   ?= infra/kind/.secrets
CERT_MANAGER_VERSION ?= v1.21.3
TLS_DIR        ?= $(OVERLAY)/.secrets/tls
KIND_IMAGE     ?=                 # optional, e.g. kindest/node:v1.34.3
APP_REPLICAS   ?= 2
# Optional PEM bundle for networks that intercept TLS (corporate proxies).
EXTRA_CA       ?=

KUBECTL := kubectl --context kind-$(CLUSTER) -n $(NAMESPACE)
comma := ,
BUILD_SECRET := $(if $(EXTRA_CA),--secret id=extra_ca$(comma)src=$(EXTRA_CA),)

.PHONY: help
help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# --- Developer machine ---------------------------------------------------------
.PHONY: setup move-to-wsl
SETUP_ARGS ?=
setup: ## Install the tools this project needs (SETUP_ARGS="--dry-run", see --help)
	scripts/setup-dev.sh $(SETUP_ARGS)

move-to-wsl: ## WSL: copy this repository from /mnt/c to ~/athena (same branch)
	scripts/move-to-wsl.sh

# --- Images ------------------------------------------------------------------
.PHONY: build build-app build-db build-test
build: build-app build-db ## Build both images

build-app: ## Build the athena_app image
	docker build $(BUILD_SECRET) --build-arg ATHENA_VERSION=$(VERSION) \
	  -f docker/app/Dockerfile -t $(APP_IMAGE) .

build-db: ## Build the athena_db image
	docker build $(BUILD_SECRET) -t $(DB_IMAGE) docker/db

build-test: ## Build test images (athena_app:test, athena_db:test)
	docker build $(BUILD_SECRET) --target test -f docker/app/Dockerfile -t athena_app:test .
	docker build $(BUILD_SECRET) -t athena_db:test docker/db

# --- Tests -------------------------------------------------------------------
.PHONY: test test-backend test-frontend test-infra test-scripts lint
test: test-backend test-frontend test-infra test-scripts ## Run every test suite

test-backend: build-test ## Backend tests in a container against a real athena_db
	scripts/test-backend.sh

test-frontend: ## Frontend type-check and unit tests
	cd frontend && npm ci --no-audit --no-fund && npm run typecheck && npm test

test-infra: build-test ## Manifest invariants + athena_db image behaviour
	cd backend && uv run --frozen pytest -c ../infra/pytest.ini ../infra/tests

test-scripts: ## Shell script tests (bats): scripts/setup-dev.sh
	cd scripts/tests && npm ci --no-audit --no-fund && npx --no-install bats .

SHELL_SCRIPTS := scripts/*.sh scripts/lib/*.sh scripts/tests/*.bats docker/db/*.sh docker/db/initdb/*.sh
lint: openapi-check ## Ruff lint and format check, ShellCheck on every shell script, OpenAPI drift check
	cd backend && uv run --frozen ruff check . ../infra && uv run --frozen ruff format --check . ../infra
	cd backend && uv run --frozen shellcheck $(addprefix ../,$(SHELL_SCRIPTS))

SPECTACULAR := cd backend && DJANGO_SETTINGS_MODULE=athena.settings.test uv run --frozen \
  python manage.py spectacular --format openapi-json --validate --fail-on-warn

.PHONY: openapi openapi-check
openapi: ## Regenerate docs/openapi.json from the code
	$(SPECTACULAR) --file ../docs/openapi.json

openapi-check: ## Fail if docs/openapi.json is out of date
	$(SPECTACULAR) --file /tmp/athena-openapi.json
	diff -q docs/openapi.json /tmp/athena-openapi.json

# --- Quick local run (Docker only, no Kubernetes) -------------------------------
.PHONY: local-up local-demo local-down local-reset local-logs demo
LOCAL_IMAGE   ?= athena_app:local
LOCAL_COMPOSE := docker compose -f compose.yaml

local-up: ## Quick run without Kubernetes: build, start, http://127.0.0.1:8000 (Docker only)
	$(MAKE) build-app APP_IMAGE=$(LOCAL_IMAGE)
	$(LOCAL_COMPOSE) up -d --wait
	@echo "Athena is up at http://127.0.0.1:8000/ (sign up: the first account is the Admin, then run make local-demo)"

local-demo: ## Quick run: add the demo project and cases (sign up first)
	$(LOCAL_COMPOSE) exec app python manage.py seed_demo

local-down: ## Quick run: stop both containers (data kept)
	$(LOCAL_COMPOSE) down

local-reset: ## Quick run: stop and delete the local database
	$(LOCAL_COMPOSE) down --volumes

local-logs: ## Quick run: follow the app and database logs
	$(LOCAL_COMPOSE) logs -f

demo: ## Cluster: add the demo project and cases (sign up first)
	$(KUBECTL) exec deploy/athena-app -- python manage.py seed_demo

# --- Local cluster -------------------------------------------------------------
.PHONY: cert-status preflight cluster-up cluster-down cluster-stop cluster-start cert-manager secrets load deploy migrate up down renew-certs
cluster-up: ## Create the kind cluster (HTTPS on 127.0.0.1:443, Secrets encrypted in etcd)
	@kind get clusters | grep -qx '$(CLUSTER)' || scripts/kind-cluster.sh preflight
	scripts/gen-etcd-encryption.sh $(KIND_SECRETS)
	sed 's|@@SECRETS_DIR@@|$(abspath $(KIND_SECRETS))|' $(KIND_CONFIG) > $(KIND_SECRETS)/cluster.rendered.yaml
	@kind get clusters | grep -qx '$(CLUSTER)' || \
	  CLUSTER=$(CLUSTER) scripts/kind-cluster.sh create $(KIND_SECRETS)/cluster.rendered.yaml \
	    $(if $(strip $(KIND_IMAGE)),--image $(strip $(KIND_IMAGE)),) --wait 180s

preflight: ## Check this machine can run the kind cluster (Docker, cgroup v2, repo location, limits)
	scripts/kind-cluster.sh preflight

cluster-stop: stop ## Stop everything: app, database, then the kind node itself (all data kept)
	docker stop $(CLUSTER)-control-plane

cluster-start: ## Start a stopped kind node, wait for Kubernetes, then the database and app
	docker start $(CLUSTER)-control-plane
	@for i in $$(seq 90); do \
	  kubectl --context kind-$(CLUSTER) get --raw /readyz >/dev/null 2>&1 && exit 0; sleep 2; \
	done; echo "Kubernetes API did not come back within 180s; try: docker logs $(CLUSTER)-control-plane" >&2; exit 1
	kubectl --context kind-$(CLUSTER) wait --for=condition=Ready node --all --timeout=180s
	$(MAKE) start

cluster-down: ## Delete the kind cluster and ALL its data
	kind delete cluster --name $(CLUSTER)

secrets: ## Generate local secrets, TLS certificates and the backup key once (kept if present)
	AGE_IMAGE=$(DB_IMAGE) scripts/gen-backup-key.sh $(OVERLAY)/.secrets/backup
	scripts/gen-secrets.sh $(OVERLAY)/.secrets
	CA_ONLY=1 scripts/gen-certs.sh $(TLS_DIR) $(NAMESPACE)

load: ## Copy the images into the kind node
	kind load docker-image --name $(CLUSTER) $(APP_IMAGE) $(DB_IMAGE)

cert-manager: ## Install cert-manager (pinned) and wait until its webhook answers
	kubectl --context kind-$(CLUSTER) apply -f https://github.com/cert-manager/cert-manager/releases/download/$(CERT_MANAGER_VERSION)/cert-manager.yaml
	kubectl --context kind-$(CLUSTER) -n cert-manager wait --for=condition=Available deployment --all --timeout=300s

deploy: secrets ## Apply manifests, issue certificates, run migrations, wait for rollout
	$(KUBECTL) delete job athena-migrate --ignore-not-found
	@# Retry: cert-manager's webhook can take a few seconds to accept requests.
	for attempt in 1 2 3 4 5 6; do \
	  kubectl --context kind-$(CLUSTER) apply -k $(OVERLAY) && break; \
	  [ $$attempt -lt 6 ] || exit 1; echo "retrying apply in 10s"; sleep 10; \
	done
	@# Issuer first: if the CA is unusable, say so now rather than after 5 minutes.
	$(KUBECTL) wait --for=condition=Ready issuer/athena-ca --timeout=120s || \
	  { CLUSTER=$(CLUSTER) NAMESPACE=$(NAMESPACE) TLS_DIR=$(TLS_DIR) scripts/cert-status.sh; exit 1; }
	$(KUBECTL) wait --for=condition=Ready certificate --all --timeout=300s || \
	  { CLUSTER=$(CLUSTER) NAMESPACE=$(NAMESPACE) TLS_DIR=$(TLS_DIR) scripts/cert-status.sh; exit 1; }
	$(KUBECTL) rollout status statefulset/athena-db --timeout=300s
	$(KUBECTL) wait --for=condition=complete job/athena-migrate --timeout=600s
	$(KUBECTL) rollout status deployment/athena-app --timeout=300s
	@echo "Athena is up at https://127.0.0.1/ (trust $(TLS_DIR)/ca.crt to avoid browser warnings)"

cert-status: ## Explain the state of cert-manager, the Issuer and every Certificate
	CLUSTER=$(CLUSTER) NAMESPACE=$(NAMESPACE) TLS_DIR=$(TLS_DIR) scripts/cert-status.sh

renew-certs: ## Renew every certificate now (normally automatic, 30 days before expiry)
	scripts/renew-certs.sh $(CLUSTER) $(NAMESPACE)

migrate: ## Re-run database migrations
	$(KUBECTL) delete job athena-migrate --ignore-not-found
	kubectl --context kind-$(CLUSTER) apply -k $(OVERLAY)
	$(KUBECTL) wait --for=condition=complete job/athena-migrate --timeout=600s

up: cluster-up cert-manager build load deploy ## Everything: cluster, cert-manager, images, deploy

down: stop ## Stop app and database (data is kept)

# --- Start/stop together or individually (state is preserved) -----------------
.PHONY: start stop start-app stop-app start-db stop-db
start: start-db start-app ## Start database, then app
stop: stop-app stop-db ## Stop app, then database

start-db: ## Start the database
	$(KUBECTL) scale statefulset/athena-db --replicas=1
	$(KUBECTL) rollout status statefulset/athena-db --timeout=300s

stop-db: ## Stop the database (volume kept)
	$(KUBECTL) scale statefulset/athena-db --replicas=0

start-app: ## Start the app (HPA resumes scaling)
	$(KUBECTL) scale deployment/athena-app --replicas=$(APP_REPLICAS)
	$(KUBECTL) rollout status deployment/athena-app --timeout=300s

stop-app: ## Stop the app (the HPA is paused while at 0 replicas)
	$(KUBECTL) scale deployment/athena-app --replicas=0

# --- Backups (age-encrypted; the private key stays on this machine) ------------
.PHONY: backup backups backup-fetch restore
BACKUP_ENV := CLUSTER=$(CLUSTER) NAMESPACE=$(NAMESPACE) DB_IMAGE=$(DB_IMAGE)

backup: ## Run an encrypted backup now and wait for it
	job=athena-backup-manual-$$(date +%s); \
	$(KUBECTL) create job $$job --from=cronjob/athena-backup >/dev/null; \
	$(KUBECTL) wait --for=condition=complete job/$$job --timeout=900s; \
	$(KUBECTL) logs job/$$job

backups: ## List encrypted backups in the cluster
	$(BACKUP_ENV) scripts/backups.sh list

backup-fetch: ## Copy encrypted backups to ./backups (safe: they stay encrypted)
	$(BACKUP_ENV) scripts/backups.sh fetch backups

restore: ## Restore: make restore BACKUP=<file|latest> CONFIRM=yes (replaces DB contents)
	CONFIRM=$(CONFIRM) $(BACKUP_ENV) scripts/restore-backup.sh $(or $(BACKUP),latest) $(OVERLAY)/.secrets/backup/identity.txt

# --- Operations -------------------------------------------------------------------
.PHONY: status logs-app logs-db psql smoke e2e-browser metrics-server
status: ## Show pods, services and policies
	$(KUBECTL) get pods,svc,statefulset,deployment,hpa,pdb,networkpolicy,pvc -o wide

logs-app: ## Tail app logs
	$(KUBECTL) logs -f -l app.kubernetes.io/name=athena-app --max-log-requests=10

logs-db: ## Tail database logs
	$(KUBECTL) logs -f statefulset/athena-db

psql: ## Open psql inside the database pod (local socket only)
	$(KUBECTL) exec -it statefulset/athena-db -- psql -U postgres -d athena_db

smoke: ## Check HTTPS on 127.0.0.1, DB isolation and encryption in transit/at rest
	CA_CERT=$(TLS_DIR)/ca.crt scripts/smoke-test.sh $(CLUSTER) $(NAMESPACE)

PLAYWRIGHT_VERSION ?= 1.65.2
E2E_BASE ?= https://127.0.0.1

e2e-browser: ## Drive the UI in Chromium against the running cluster (needs an EMPTY database)
	mkdir -p .e2e/screenshots
	cd .e2e && { [ -f package.json ] || echo '{"private": true}' > package.json; }
	cd .e2e && [ -d node_modules/playwright ] || npm install --no-save --no-audit --no-fund playwright@$(PLAYWRIGHT_VERSION)
	cd .e2e && npx playwright install --with-deps chromium
	NODE_PATH=$(CURDIR)/.e2e/node_modules BASE=$(E2E_BASE) INSECURE_LOCAL_TLS=1 \
	  OUT=$(CURDIR)/.e2e/screenshots node frontend/e2e/real-api.cjs

metrics-server: ## Install metrics-server so the HPA can act (kind needs --kubelet-insecure-tls)
	kubectl --context kind-$(CLUSTER) apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
	kubectl --context kind-$(CLUSTER) -n kube-system patch deployment metrics-server --type=json \
	  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
