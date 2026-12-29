#!/usr/bin/env bash
# Puts SpecPhys on Google Cloud Run. Run it again after every change.
set -euo pipefail
cd "$(dirname "$0")"

SERVICE=specphys
REGION=${REGION:-asia-south1}   # Mumbai
KEY_SECRET=specphys-anthropic-key
CODE_SECRET=specphys-access-code
RUNNER=specphys-run

say() { printf '\n== %s\n' "$*"; }
stop() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }

command -v gcloud >/dev/null || stop "gcloud is not installed."
[ -f backend/.env ] || stop "backend/.env is missing."
PROJECT=$(gcloud config get-value project 2>/dev/null || true)
[ -n "$PROJECT" ] && [ "$PROJECT" != "(unset)" ] || stop "no project chosen. Run: gcloud config set project YOUR_PROJECT_ID"

from_env() { sed -n "s/^$1=//p" backend/.env | tail -n 1 | tr -d "\"' \r"; }
KEY=$(from_env ANTHROPIC_API_KEY)
MODEL=$(from_env CLAUDE_MODEL)
case "$KEY" in sk-ant-*) ;; *) stop "ANTHROPIC_API_KEY in backend/.env does not look like a key." ;; esac
[ -n "$MODEL" ] || stop "CLAUDE_MODEL is missing in backend/.env."

say "Project $PROJECT, region $REGION, model $MODEL"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com --quiet

say "Permissions"
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
RUNNER_EMAIL="$RUNNER@$PROJECT.iam.gserviceaccount.com"
# The app runs as its own account, which can read its two secrets and nothing else.
if ! gcloud iam service-accounts describe "$RUNNER_EMAIL" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$RUNNER" --display-name="SpecPhys server" --quiet
  sleep 10   # a new account takes a moment to exist everywhere
fi
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$NUMBER-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder --condition=None --quiet >/dev/null

say "Secrets"
# Values go in through a pipe, so they never show on screen or in the shell history.
put_secret() {
  if ! gcloud secrets describe "$1" >/dev/null 2>&1; then
    printf %s "$2" | gcloud secrets create "$1" --replication-policy=automatic --data-file=- --quiet
  elif [ "$(gcloud secrets versions access latest --secret="$1")" != "$2" ]; then
    printf %s "$2" | gcloud secrets versions add "$1" --data-file=- --quiet
  fi
  gcloud secrets add-iam-policy-binding "$1" --member="serviceAccount:$RUNNER_EMAIL" \
    --role=roles/secretmanager.secretAccessor --quiet >/dev/null
}
CODE=${NEW_ACCESS_CODE:-$(gcloud secrets versions access latest --secret="$CODE_SECRET" 2>/dev/null || true)}
if [ -z "$CODE" ]; then
  CODE=$(python3 -c "import secrets; a='abcdefghjkmnpqrstuvwxyz23456789'; print('-'.join(''.join(secrets.choice(a) for _ in range(4)) for _ in range(3)))")
fi
put_secret "$KEY_SECRET" "$KEY"
put_secret "$CODE_SECRET" "$CODE"

say "Building and deploying (about 5 to 10 minutes the first time)"
gcloud run deploy "$SERVICE" --source . --region "$REGION" --service-account "$RUNNER_EMAIL" \
  --allow-unauthenticated --cpu 2 --memory 2Gi --cpu-boost --timeout 600 \
  --min-instances 0 --max-instances 1 --concurrency 20 \
  --set-secrets "ANTHROPIC_API_KEY=$KEY_SECRET:latest,ACCESS_CODE=$CODE_SECRET:latest" \
  --set-env-vars "CLAUDE_MODEL=$MODEL,DAILY_PAPERS=${DAILY_PAPERS:-20},DAILY_QUESTIONS=${DAILY_QUESTIONS:-100}" \
  --quiet

# Each deploy stores a new image. Keep the newest two, so storage does not grow. Not essential: ignore errors.
POLICY=$(mktemp)
cat > "$POLICY" <<'JSON'
[{"name": "keep-two", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 2}},
 {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "1d"}}]
JSON
gcloud artifacts repositories set-cleanup-policies cloud-run-source-deploy --location="$REGION" \
  --policy="$POLICY" --no-dry-run --quiet >/dev/null 2>&1 || true
rm -f "$POLICY"

URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')
if curl -fsS -m 90 "$URL/api/health" >/dev/null; then OK="It answers."; else OK="It did not answer yet: wait a minute and open it."; fi
printf '\nDone. %s\n  Link:        %s\n  Access code: %s\n' "$OK" "$URL" "$CODE"
