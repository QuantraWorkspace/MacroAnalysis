#!/usr/bin/env bash
# Deploy Macro Terminal web to GCP Cloud Run (FinhubKH) + print Cloudflare DNS steps.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT_ID="${GCP_PROJECT_ID:-project-ea5b541d-4e8a-4905-be8}"
REGION="${GCP_REGION:-asia-southeast1}"
SERVICE="${GCP_SERVICE:-macro-terminal}"
REPO="${GCP_ARTIFACT_REPO:-macro-terminal}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}"
DOMAIN="${MACRO_DOMAIN:-macro.finhubkh.com}"

cd "$ROOT"

echo "==> Project: ${PROJECT_ID}  Region: ${REGION}  Service: ${SERVICE}"
gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> Enabling APIs"
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  cloudbuild.googleapis.com \
  --project="$PROJECT_ID"

echo "==> Artifact Registry repo"
if ! gcloud artifacts repositories describe "$REPO" --location="$REGION" --project="$PROJECT_ID" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$REPO" \
    --repository-format=docker \
    --location="$REGION" \
    --description="Macro Terminal web images" \
    --project="$PROJECT_ID"
fi

ensure_secret() {
  local name="$1"
  local value="$2"
  if gcloud secrets describe "$name" --project="$PROJECT_ID" >/dev/null 2>&1; then
    echo "    secret ${name} exists (leaving value unchanged)"
  else
    printf '%s' "$value" | gcloud secrets create "$name" \
      --project="$PROJECT_ID" \
      --replication-policy=automatic \
      --data-file=-
    echo "    created secret ${name}"
  fi
}

echo "==> Secrets"
GENERATED_PASSWORD=0
if [[ -z "${MACRO_SITE_PASSWORD:-}" ]]; then
  if gcloud secrets describe macro-site-password --project="$PROJECT_ID" >/dev/null 2>&1; then
    # Keep the existing Secret Manager value; do not invent a throwaway password.
    MACRO_SITE_PASSWORD="placeholder-not-used"
    echo "    reusing existing macro-site-password secret"
  else
    MACRO_SITE_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
    echo "    generated MACRO_SITE_PASSWORD (shown once at end)"
    GENERATED_PASSWORD=1
  fi
fi
MACRO_SESSION_SECRET="${MACRO_SESSION_SECRET:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')}"
MACRO_CSRF_SECRET="${MACRO_CSRF_SECRET:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')}"

# Pull API keys from environment or local .env without printing them.
load_env_key() {
  local name="$1"
  python3 - <<PY
from pathlib import Path
name = "${name}"
for line in Path(".env").read_text().splitlines():
    if line.startswith(name + "=") and not line.startswith(name + "_"):
        print(line.split("=", 1)[1].strip().strip('"').strip("'"))
        break
PY
}

if [[ -z "${GEMINI_API_KEY:-}" && -f "$ROOT/.env" ]]; then
  GEMINI_API_KEY="$(load_env_key GEMINI_API_KEY)"
fi
if [[ -z "${GEMINI_API_KEY:-}" ]]; then
  echo "ERROR: GEMINI_API_KEY not set and not found in .env" >&2
  exit 1
fi
if [[ -z "${FRED_API_KEY:-}" && -f "$ROOT/.env" ]]; then
  FRED_API_KEY="$(load_env_key FRED_API_KEY)"
fi
if [[ -z "${FRED_API_KEY:-}" ]]; then
  echo "ERROR: FRED_API_KEY not set and not found in .env" >&2
  exit 1
fi

ensure_secret macro-site-password "$MACRO_SITE_PASSWORD"
ensure_secret macro-session-secret "$MACRO_SESSION_SECRET"
ensure_secret macro-csrf-secret "$MACRO_CSRF_SECRET"
ensure_secret gemini-api-key "$GEMINI_API_KEY"
ensure_secret fred-api-key "$FRED_API_KEY"

# Full provider key file (.env subset) so LLM failover + FRED work the same as desktop.
RUNTIME_ENV_FILE="$(mktemp)"
python3 - <<'PY' >"$RUNTIME_ENV_FILE"
from pathlib import Path
keep = (
    'GEMINI_', 'GOOGLE_', 'INTELLIGENT_', 'FRED_', 'COARENA_', 'NVIDIA_',
    'SEALION_', 'SEA_LION_', 'ALLTICK_',
)
for line in Path('.env').read_text().splitlines():
    raw = line.strip()
    if not raw or raw.startswith('#') or '=' not in raw:
        continue
    key = raw.split('=', 1)[0].strip()
    if key.startswith(keep):
        print(raw)
PY
upsert_secret() {
  local name="$1"
  local file="$2"
  if gcloud secrets describe "$name" --project="$PROJECT_ID" >/dev/null 2>&1; then
    gcloud secrets versions add "$name" --project="$PROJECT_ID" --data-file="$file" >/dev/null
    echo "    updated secret ${name}"
  else
    gcloud secrets create "$name" --project="$PROJECT_ID" --replication-policy=automatic --data-file="$file" >/dev/null
    echo "    created secret ${name}"
  fi
}
upsert_secret macro-runtime-env "$RUNTIME_ENV_FILE"
rm -f "$RUNTIME_ENV_FILE"

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
for secret in macro-site-password macro-session-secret macro-csrf-secret gemini-api-key fred-api-key macro-runtime-env; do
  gcloud secrets add-iam-policy-binding "$secret" \
    --project="$PROJECT_ID" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role="roles/secretmanager.secretAccessor" \
    --quiet >/dev/null || true
done

echo "==> Building UI"
npm run build

echo "==> Building and pushing image ${IMAGE}"
gcloud builds submit --tag "${IMAGE}:latest" --project="$PROJECT_ID" --verbosity=warning

echo "==> Deploying Cloud Run"
gcloud run deploy "$SERVICE" \
  --project="$PROJECT_ID" \
  --region="$REGION" \
  --image="${IMAGE}:latest" \
  --platform=managed \
  --allow-unauthenticated \
  --port=8080 \
  --memory=2Gi \
  --cpu=2 \
  --min-instances=1 \
  --max-instances=1 \
  --timeout=300 \
  --cpu-boost \
  --no-cpu-throttling \
  --session-affinity \
  --set-env-vars="MACRO_WEB_MODE=1,MACRO_BIND_HOST=0.0.0.0,MACRO_PUBLIC_HOSTS=${DOMAIN},GEMINI_MODEL=${GEMINI_MODEL:-gemini-flash-lite-latest},MACRO_RUNTIME_ENV_FILE=/var/secrets/macro.env,MACRO_FF_CALENDAR_PROXY=https://${DOMAIN}/__upstream/ff-calendar" \
  --set-secrets="MACRO_SITE_PASSWORD=macro-site-password:latest,MACRO_SESSION_SECRET=macro-session-secret:latest,MACRO_CSRF_SECRET=macro-csrf-secret:latest,GEMINI_API_KEY=gemini-api-key:latest,FRED_API_KEY=fred-api-key:latest,/var/secrets/macro.env=macro-runtime-env:latest"

SERVICE_URL="$(gcloud run services describe "$SERVICE" --project="$PROJECT_ID" --region="$REGION" --format='value(status.url)')"
echo "==> Service URL: ${SERVICE_URL}"

echo "==> Cloudflare Worker proxy (preferred for finhubkh.com)"
if [[ -d "$ROOT/deploy/cf-proxy" ]]; then
  (cd "$ROOT/deploy/cf-proxy" && npx --yes wrangler@4.92.0 deploy) || echo "    wrangler deploy skipped — run manually from deploy/cf-proxy"
fi

echo
echo "URLs:"
echo "  Cloud Run: ${SERVICE_URL}"
echo "  Public:    https://${DOMAIN}"
echo "  Health:    curl -sS https://${DOMAIN}/api/health"
if [[ "$GENERATED_PASSWORD" == "1" ]]; then
  echo
  echo "SITE PASSWORD (save now): ${MACRO_SITE_PASSWORD}"
fi
