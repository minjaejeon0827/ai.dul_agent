#!/usr/bin/env bash
# 아이들 에이전트 — GCP Cloud Run 배포(서울 리전 asia-northeast3). AWS 미사용.
# 구성: Cloud Run(API+정적 프런트) · Cloud SQL for MySQL 8 · Memorystore(Redis) · Secret Manager · Artifact Registry
# 사용: PROJECT_ID=my-proj ./deploy/gcp/deploy.sh [setup|build|deploy|all]
# 한 번에 다 하지 말고 setup → build → deploy 순서로 결과를 확인하며 진행하세요.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?PROJECT_ID 를 지정하세요}"
REGION="${REGION:-asia-northeast3}"
SERVICE="${SERVICE:-aidul-agent}"
REPO="${REPO:-aidul}"
SQL_INSTANCE="${SQL_INSTANCE:-aidul-mysql}"
REDIS_INSTANCE="${REDIS_INSTANCE:-aidul-redis}"
VPC_CONNECTOR="${VPC_CONNECTOR:-aidul-connector}"
SA_NAME="${SA_NAME:-aidul-run}"
TAG="${TAG:-$(date +%Y%m%d-%H%M%S)}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${SERVICE}:${TAG}"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

log() { printf '\n[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }

secret_upsert() {  # 이름, 값(표준입력) — 값은 명령줄에 남기지 않음
  local name="$1"
  if gcloud secrets describe "$name" --project "$PROJECT_ID" >/dev/null 2>&1; then
    gcloud secrets versions add "$name" --data-file=- --project "$PROJECT_ID"
  else
    gcloud secrets create "$name" --replication-policy=automatic --data-file=- --project "$PROJECT_ID"
  fi
}

setup() {
  log "API 활성화"
  gcloud services enable storage.googleapis.com run.googleapis.com artifactregistry.googleapis.com sqladmin.googleapis.com \
    secretmanager.googleapis.com redis.googleapis.com vpcaccess.googleapis.com cloudbuild.googleapis.com \
    --project "$PROJECT_ID"

  log "Artifact Registry 저장소"
  gcloud artifacts repositories describe "$REPO" --location "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1 || \
    gcloud artifacts repositories create "$REPO" --repository-format=docker --location "$REGION" --project "$PROJECT_ID"

  log "실행 서비스 계정(최소 권한)"
  gcloud iam service-accounts describe "$SA_EMAIL" --project "$PROJECT_ID" >/dev/null 2>&1 || \
    gcloud iam service-accounts create "$SA_NAME" --display-name "Aidul Cloud Run" --project "$PROJECT_ID"
  for role in roles/cloudsql.client roles/secretmanager.secretAccessor; do
    gcloud projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:${SA_EMAIL}" --role "$role" --condition=None >/dev/null
  done

  log "Cloud SQL(MySQL 8.0) — 공개 IP 없이 Cloud SQL 커넥터(유닉스 소켓)로만 접속"
  gcloud sql instances describe "$SQL_INSTANCE" --project "$PROJECT_ID" >/dev/null 2>&1 || \
    gcloud sql instances create "$SQL_INSTANCE" --database-version=MYSQL_8_0 --region "$REGION" \
      --tier=db-g1-small --storage-auto-increase --backup-start-time=18:00 --project "$PROJECT_ID"
  gcloud sql databases create aidul --instance "$SQL_INSTANCE" --charset=utf8mb4 --collation=utf8mb4_unicode_ci \
    --project "$PROJECT_ID" 2>/dev/null || true
  DB_PASS="$(openssl rand -base64 32 | tr -d '=+/')"
  gcloud sql users create aidul --instance "$SQL_INSTANCE" --password "$DB_PASS" --project "$PROJECT_ID" 2>/dev/null || \
    gcloud sql users set-password aidul --instance "$SQL_INSTANCE" --password "$DB_PASS" --project "$PROJECT_ID"
  printf '%s' "$DB_PASS" | secret_upsert aidul-mysql-password

  log "Memorystore(Redis) + 서버리스 VPC 커넥터"
  gcloud redis instances describe "$REDIS_INSTANCE" --region "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1 || \
    gcloud redis instances create "$REDIS_INSTANCE" --size=1 --region "$REGION" --redis-version=redis_7_0 --project "$PROJECT_ID"
  gcloud compute networks vpc-access connectors describe "$VPC_CONNECTOR" --region "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1 || \
    gcloud compute networks vpc-access connectors create "$VPC_CONNECTOR" --region "$REGION" --range 10.8.0.0/28 --project "$PROJECT_ID"

  log "카드 결과 공유용 Cloud Storage 버킷(인스턴스가 여러 개여도 다운로드 가능, 7일 뒤 자동 삭제)"
  gcloud storage buckets describe "gs://${PROJECT_ID}-aidul-reports" --project "$PROJECT_ID" >/dev/null 2>&1 || {
    gcloud storage buckets create "gs://${PROJECT_ID}-aidul-reports" --location "$REGION" --uniform-bucket-level-access \
      --public-access-prevention --project "$PROJECT_ID"
    printf '{"rule":[{"action":{"type":"Delete"},"condition":{"age":7}}]}' > /tmp/aidul-lifecycle.json
    gcloud storage buckets update "gs://${PROJECT_ID}-aidul-reports" --lifecycle-file=/tmp/aidul-lifecycle.json
  }
  gcloud storage buckets add-iam-policy-binding "gs://${PROJECT_ID}-aidul-reports" \
    --member "serviceAccount:${SA_EMAIL}" --role roles/storage.objectUser >/dev/null

  log "비밀값(Secret Manager) — 대화형으로 입력받아 저장"
  openssl rand -hex 32 | secret_upsert aidul-jwt-secret
  openssl rand -hex 24 | secret_upsert aidul-api-keys
  for s in aidul-openai-api-key aidul-data-go-kr-key aidul-careernet-key aidul-kosis-key; do
    read -r -s -p "$s 값(없으면 Enter): " v; echo
    printf '%s' "${v:-unset}" | secret_upsert "$s"
  done
}

build() {
  log "이미지 빌드·푸시(Cloud Build): $IMAGE"
  gcloud builds submit --project "$PROJECT_ID" --region "$REGION" --tag "$IMAGE" .
}

deploy() {
  REDIS_HOST="$(gcloud redis instances describe "$REDIS_INSTANCE" --region "$REGION" --project "$PROJECT_ID" --format='value(host)')"
  SQL_CONN="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
  log "Cloud Run 배포: $SERVICE"
  gcloud run deploy "$SERVICE" \
    --project "$PROJECT_ID" --region "$REGION" --image "$IMAGE" \
    --service-account "$SA_EMAIL" \
    --port 8080 --memory 2Gi --cpu 2 --concurrency 40 --timeout 60 \
    --min-instances 1 --max-instances 10 \
    --execution-environment gen2 --no-cpu-throttling \
    --add-volume "name=reports,type=cloud-storage,bucket=${PROJECT_ID}-aidul-reports" \
    --add-volume-mount "volume=reports,mount-path=/app/reports" \
    --allow-unauthenticated \
    --add-cloudsql-instances "$SQL_CONN" \
    --vpc-connector "$VPC_CONNECTOR" --vpc-egress private-ranges-only \
    --set-env-vars "^@^ENV=production@LOG_JSON=true@USE_MYSQL=true@MYSQL_USER=aidul@MYSQL_DATABASE=aidul@MYSQL_UNIX_SOCKET=/cloudsql/${SQL_CONN}@REDIS_URL=redis://${REDIS_HOST}:6379/0@JOB_RUNNER=background@LLM_PROVIDER=auto@DEMO_PASSWORD=@ALLOWED_HOSTS=${ALLOWED_HOSTS:-*.run.app}@CORS_ORIGINS=${CORS_ORIGINS:?CORS_ORIGINS 를 지정하세요(예: https://aidul.example.com)}" \
    --set-secrets "MYSQL_PASSWORD=aidul-mysql-password:latest,JWT_SECRET=aidul-jwt-secret:latest,API_KEYS=aidul-api-keys:latest,OPENAI_API_KEY=aidul-openai-api-key:latest,DATA_GO_KR_SERVICE_KEY=aidul-data-go-kr-key:latest,CAREERNET_API_KEY=aidul-careernet-key:latest,KOSIS_API_KEY=aidul-kosis-key:latest"
  URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --project "$PROJECT_ID" --format='value(status.url)')"
  log "배포 완료: $URL"
  curl -fsS "$URL/healthz" && echo
  log "운영에서는 /docs 가 404 여야 합니다:"; curl -s -o /dev/null -w '%{http_code}\n' "$URL/docs"
}

case "${1:-all}" in
  setup) setup ;;
  build) build ;;
  deploy) deploy ;;
  all) setup; build; deploy ;;
  *) echo "사용법: $0 [setup|build|deploy|all]"; exit 2 ;;
esac
