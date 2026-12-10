#!/usr/bin/env bash
# One-command deployment to Google Cloud Run (run it in Google Cloud Shell).
#
#   bash deploy.sh                      # uses the current gcloud project, region us-central1
#   bash deploy.sh my-project europe-west1
#   ENABLE_GEMINI=0 bash deploy.sh      # skip Vertex AI (assistant uses its rule-based engine)
#
# Cloud Run builds the root Dockerfile with Cloud Build and prints the public URL.
set -euo pipefail

PROJECT_ID="${1:-$(gcloud config get-value project 2>/dev/null || true)}"
REGION="${2:-us-central1}"
SERVICE="${SERVICE:-medsupply-ai}"
ENABLE_GEMINI="${ENABLE_GEMINI:-1}"

if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "No Google Cloud project selected. Run: bash deploy.sh <PROJECT_ID>" >&2
  exit 1
fi

gcloud config set project "${PROJECT_ID}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

echo "==> Enabling Cloud Run, Cloud Build and Artifact Registry APIs (first run takes ~1 min)"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

echo "==> Allowing the default build service account to build from source"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${RUNTIME_SA}" --role="roles/run.builder" --condition=None >/dev/null

ENV_VARS="APP_ENV=production,ENABLE_DOCS=false"
if [[ "${ENABLE_GEMINI}" == "1" ]]; then
  echo "==> Enabling Gemini on Vertex AI (keyless, via the service account)"
  if gcloud services enable aiplatform.googleapis.com \
    && gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
      --member="serviceAccount:${RUNTIME_SA}" --role="roles/aiplatform.user" --condition=None >/dev/null; then
    ENV_VARS="${ENV_VARS},GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION}"
  else
    echo "    Could not enable Vertex AI; the assistant will use its rule-based engine."
  fi
fi

deploy() {
  gcloud run deploy "${SERVICE}" \
    --source . \
    --region "${REGION}" \
    --allow-unauthenticated \
    --port 8080 \
    --cpu 1 \
    --memory 512Mi \
    --min-instances 0 \
    --max-instances 1 \
    --concurrency 80 \
    --set-env-vars "${ENV_VARS}" \
    --quiet
}

echo "==> Building and deploying ${SERVICE} to ${REGION}"
if ! deploy; then
  echo "    First attempt failed (new IAM grants can take a few minutes to apply). Retrying in 90 s..."
  sleep 90
  deploy
fi

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "==> Health check"
curl -fsS "${URL}/api/health" && echo
echo
echo "Deployed! Cloud Run URL: ${URL}"
