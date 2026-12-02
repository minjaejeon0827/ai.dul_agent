# 실행 가이드

## 0. 준비물

| 도구 | 버전 | 필수 여부 |
|---|---|---|
| Python | 3.13 | 필수 |
| Node.js | 22 | 화면 빌드 시 |
| MySQL | 8.0 | 선택(없으면 개발 모드에서 메모리 저장소로 자동 전환, 운영은 필수) |
| Redis | 7 | 선택(없으면 그림 세션·속도 제한을 메모리에 보관, 단일 인스턴스 한정) |
| Google Chrome + chromedriver | 같은 메이저 버전 | 크롤러의 Selenium 경로만 |
| Docker | 24+ | 컨테이너 실행 시 |

## 1. 가장 빨리 띄우기(5분, DB 없이)

```bash
cd backend
python -m pip install -r requirements-dev.txt
cp .env.example .env
# .env 에서 최소한 아래만 바꾸세요
#   API_KEYS=<아무 긴 문자열>   JWT_SECRET=<32자 이상>   DEMO_PASSWORD=<데모 비밀번호>
#   USE_MYSQL=false   REDIS_URL=

python scripts/build_quote_dataset.py      # 문구 데이터(JSON·CSV)
python scripts/build_golden.py             # 골든셋
python scripts/make_sample_drawings.py     # 예시 그림 12장
python scripts/publish_samples.py          # 화면용 예시 그림 복사

cd ../frontend && npm ci && npm run build   # → backend/static
cd ../backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

브라우저에서 `http://127.0.0.1:8000` 을 열고 `demo` / `.env` 의 `DEMO_PASSWORD` 로 로그인합니다. 개발 모드(`ENV=development`)에서는 `http://127.0.0.1:8000/docs` 에 Swagger 가 열립니다.

화면을 고치면서 보려면 `cd frontend && npm run dev`(5173 포트, `/api` 는 8000 으로 프록시)를 함께 켭니다.

## 2. MySQL·Redis 까지 붙여서 실행

```sql
-- MySQL 8 (root 로)
CREATE DATABASE aidul CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'aidul'@'localhost' IDENTIFIED BY '<비밀번호>';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER, REFERENCES ON aidul.* TO 'aidul'@'localhost';
-- 통합 테스트용(선택)
CREATE DATABASE aidul_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
GRANT ALL ON aidul_test.* TO 'aidul'@'localhost';
```

`.env` 에 `USE_MYSQL=true`, `MYSQL_PASSWORD=<비밀번호>`, `REDIS_URL=redis://127.0.0.1:6379/0` 을 넣고 서버를 다시 켜면, 시작할 때 스키마(`app/db/schema.sql`)를 적용하고 문구·태그 코드를 동기화합니다. `/healthz` 에서 `"store":"mysql"`, `"session_store":"redis"` 를 확인하세요.

Celery 워커를 쓰려면(선택):

```bash
# .env: JOB_RUNNER=celery, CELERY_BROKER_URL=redis://127.0.0.1:6379/1, CELERY_RESULT_BACKEND=redis://127.0.0.1:6379/2
celery -A app.tasks.celery_app.celery_app worker --loglevel=INFO --concurrency=2
```

## 3. OpenAI 연결(온라인 모드)

`.env` 에 `OPENAI_API_KEY` 를 넣고 `LLM_PROVIDER=auto`(또는 `openai`)로 두면 gpt-6-luna(선택·추측)와 text-embedding-3-large(검색)를 씁니다. 임베딩이 바뀌면 FAISS 인덱스는 내용 해시를 보고 자동으로 다시 만듭니다. 외부 호출이 실패하면 요청 단위로 오프라인 엔진으로 대체되고 응답의 `engine.llm` 에 표시됩니다.

Kanana Safeguard 를 쓰려면 vLLM 등 OpenAI 호환 서버로 `kakaocorp/kanana-safeguard-8b`·`kanana-safeguard-prompt-2.1b` 를 띄운 뒤 `KANANA_SAFEGUARD_URL`, `KANANA_PROMPT_GUARD_URL` 을 설정합니다.

## 4. Docker Compose

```bash
cp backend/.env.example backend/.env      # 값 채우기(MYSQL_PASSWORD 등)
export MYSQL_PASSWORD=<비밀번호> MYSQL_ROOT_PASSWORD=<루트 비밀번호>
docker compose up --build                 # http://localhost:8080
docker compose --profile mcp up           # MCP(streamable-http :8765) 포함 — AIDUL_MCP_ACCESS_TOKENS 필요
```

이미지에 양자화 분류기(torch CPU)를 넣으려면 `docker build --build-arg WITH_ML=true -t aidul-agent:ml .`

## 5. GCP Cloud Run 배포

```bash
gcloud auth login && gcloud config set project <PROJECT_ID>
export PROJECT_ID=<PROJECT_ID> CORS_ORIGINS=https://<서비스 도메인>
./deploy/gcp/deploy.sh setup     # API 활성화, Artifact Registry, Cloud SQL, Memorystore, VPC 커넥터, 버킷, 비밀값
./deploy/gcp/deploy.sh build     # Cloud Build 로 이미지 빌드·푸시
./deploy/gcp/deploy.sh deploy    # Cloud Run 배포 + /healthz 확인 + /docs 404 확인
```

CI/CD 는 `deploy/gcp/cloudbuild.yaml`(테스트 → Bandit·pip-audit → 빌드 → 배포)을 Cloud Build 트리거에 연결합니다. 롤백: `gcloud run services update-traffic aidul-agent --region asia-northeast3 --to-revisions <이전 리비전>=100`.

## 6. MCP 서버

```bash
cd backend
python -m app.mcp_server.server                                   # stdio(Claude Desktop 등)
python -m app.mcp_server.server --transport streamable-http --port 8765   # 로컬 HTTP
python scripts/mcp_smoke_client.py                                # 도구 전부 한 번씩 호출(서버 실행 중)
```

Claude Desktop 설정 예: `mcp/claude_desktop_config.example.json` · 원격 연결 예: `mcp/remote_http.example.json`. 외부에 열 때는 `AIDUL_MCP_ACCESS_TOKENS` 를 설정해야 기동됩니다.

## 7. 테스트·평가·보안 점검

```bash
make test        # pytest(커버리지) + vitest
make e2e         # 브라우저 E2E(서버 실행 중)
make eval        # 골든셋 평가 → backend/reports/eval_report.md
make security    # Bandit + pip-audit
make redteam     # Promptfoo(서버 실행 중, AIDUL_API_KEY 필요)
make quantize    # FP32 / PTQ 동적·정적 / QAT 비교 → backend/reports/quantization_report.md
make openapi     # docs/api/openapi.json
```

MySQL 통합 테스트까지 돌리려면 `AIDUL_TEST_MYSQL=1 MYSQL_PASSWORD=<비밀번호> python -m pytest tests -q`.

## 8. 수집기(크롤러)

```bash
python -m crawler.run_crawl --fixtures tests/fixtures/crawler --out data/candidates_fixture   # 오프라인 재현
python -m crawler.run_crawl --out data/candidates --mysql                                     # 실제 수집(인터넷 필요)
python -m crawler.verify_sources                                                              # 등록 문구 원문 대조
```

Selenium 은 크롬과 같은 메이저 버전의 chromedriver 가 필요합니다. `CHROMEDRIVER_PATH` 를 지정하거나 `pip install chromedriver-py==<크롬 버전>` 을 쓰세요.

## 9. 자주 겪는 문제

| 증상 | 원인 | 해결 |
|---|---|---|
| 기동 시 `JWT_SECRET … 필수` | `ENV=production` 인데 비밀값 없음 | `.env` 또는 Secret Manager 확인 |
| `/healthz` 의 store 가 `memory` | MySQL 접속 실패(개발 모드 자동 전환) | 로그의 "MySQL 초기화 실패" 확인, 계정·권한 |
| 400 Invalid host header | `ALLOWED_HOSTS` 에 접속 도메인 없음 | 도메인 추가(Cloud Run 은 `*.run.app`) |
| 429 | 속도 제한 | `RATE_LIMIT_*` 조정(운영은 신중히) |
| Open API 503 `OP_NOT_CONFIGURED` | 상세기능 경로 미설정 | 활용명세 확인 후 `OPENAPI_OPERATIONS` |
| 카드 이미지 한글 깨짐 | 서버에 CJK 글꼴 없음 | `fonts-noto-cjk` 설치 또는 `FONT_PATH` |
| Selenium `SessionNotCreated` | 크롬·드라이버 버전 불일치 | 같은 메이저 버전 드라이버 |
