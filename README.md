# Monsoon Sentinel — Urban Waterlogging Risk & Response System
**Serverless urban waterlogging triage, supervisor dispatch, and evidence tracking on AWS.**

[![CI](https://github.com/Harshit-collab104/MonsoonSentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/Harshit-collab104/MonsoonSentinel/actions/workflows/ci.yml)

```mermaid
flowchart LR
  UI["React Dashboard (Vite + Amplify)"] --> APIGW["Amazon API Gateway (/Prod)"]
  APIGW --> LAMBDA["AWS Lambda (FastAPI + Mangum)"]
  LAMBDA --> DDB["Amazon DynamoDB (pk / sk)"]
  LAMBDA --> S3["Amazon S3 (evidence/*, archives/*)"]
  LAMBDA --> MOCK["SageMakerInferenceAdapter (Mock)"]
```

---

## Overview

**Monsoon Sentinel** is an urban drainage monitoring and incident response management application built for municipal flood operations. Citizens report street waterlogging or blocked storm drains, a deterministic risk engine scores severity using synthetic ward/weather inputs, an agent orchestrator guides triage, and human supervisors authorize dispatches, verify post-clearance readings, and archive closed incidents.

### Architecture & Implementation Reality
- **Serverless API Runtime**: Python 3.12 **FastAPI** application packaged as an **AWS Lambda** zip deployment via **AWS SAM** ([`template.yaml`](template.yaml)), adapted through **Mangum** behind **Amazon API Gateway** (Regional `/Prod` stage).
- **Pluggable Persistence**: Switch between **SQLite** (local development) and **Amazon DynamoDB** via `STORAGE_BACKEND="sqlite" | "dynamodb"`.
- **DynamoDB Key Schema & Concurrency**: Single-table schema with partition key `pk = INCIDENT#<id>` and sort key `sk = METADATA` (no secondary indexes; list operations use table `Scan`). Conditional `PutItem` expressions enforce atomic state transitions (`attribute_exists(pk) AND #st = :expected_st`) and atomic `APPROVED`-only response task dispatch (`attribute_exists(pk) AND #st = :approved_st AND (#has_task = :false_val OR attribute_not_exists(has_active_task))`).
- **Deterministic Risk Scoring & Mock Inference**: Risk scores come from rule-based Python logic (`RiskEngine`). The `SageMakerInferenceAdapter` runs in deterministic mock mode (`USE_MOCK_SAGEMAKER=true`); no SageMaker endpoint is deployed.
- **Synthetic Telemetry & Weather Inputs**: Environmental weather, rainfall gauges, ward drainage baselines (`EnvironmentalDataService`), and post-clearance culvert sensor readings are synthetic/simulated data for demonstration and workflow testing.
- **Private Amazon S3 Storage**: Evidence uploads (`evidence/<incident_id>/...`) and archived closed incidents (`archives/<incident_id>.json`) are stored in a private encrypted S3 bucket (`AES256`). Access to evidence objects uses short-lived presigned `GetObject` URLs that are validated against an existing incident record before signing.
- **Security Controls**: CORS is restricted via `ALLOWED_ORIGINS` (wildcards rejected), raw internal exception strings are sanitized before returning HTTP responses, and supervisor routes (`approval`, `tasks`, `resolve`, `verify`, `redispatch`, `override-verify`, `cancel`, `archive`) require `SUPERVISOR_API_KEY` (`X-API-Key` or `Authorization: Bearer`) while citizen report submission remains public.
- **Frontend SPA**: React 19 single-page application bundled with Vite 8 and hosted on **AWS Amplify Hosting**.

---

## Technology Stack

- **Backend**: Python 3.12+, FastAPI, Mangum, Uvicorn, Pydantic v2, Boto3
- **Agent Orchestration**: Strands Agents SDK (`strands-agents`)
- **Inference Mode**: `SageMakerInferenceAdapter` deterministic local mock (`USE_MOCK_SAGEMAKER=true`)
- **Database & Object Storage**:
  - **Amazon DynamoDB**: Existing table using composite primary key `pk` (`HASH`) = `INCIDENT#<id>`, `sk` (`RANGE`) = `METADATA`
  - **Amazon S3**: Existing private bucket for `evidence/*` uploads and `archives/*` JSON cold storage
  - **SQLite**: Local repository implementing the same `IncidentRepositoryBase` contract
- **Frontend**: React 19, Vite 8, Tailwind CSS v4, Leaflet, Lucide Icons
- **Testing & CI**: `pytest` with `moto` AWS mocking + GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml))

---

## Core Incident Workflow

```
[1. Citizen Report (Public)] ──> [2. Risk & Priority (Synthetic Telemetry + Mock AI)]
                                                    │
[4. Dispatch Task (APPROVED only)] <── [3. Supervisor Approval (Auth Required)]
        │
[5. Resolution & Evidence (S3)] ──> [6. Telemetry / Manual Verification] ──> [7. Archive to S3]
```

1. **Citizen Report (`POST /api/v1/incidents`)**: Public endpoint validating GPS coordinates, ward ID, water depth, and blockage level (`NEW`).
2. **Environmental & Risk Evaluation (`POST /api/v1/incidents/{id}/analyze`)**: Transitions to `ANALYZING` and evaluates synthetic ward/weather baselines (`EnvironmentalDataService`), deterministic risk rules (`RiskEngine`), and mock SageMaker adjustment.
3. **Prioritization & Recommendation (`POST /api/v1/incidents/{id}/prioritize`, `.../recommend`, or `.../triage`)**: Ranks active incidents (`PRIORITIZED`) and prepares an action recommendation (`RECOMMENDED` -> `AWAITING_APPROVAL`).
4. **Supervisor Review & Task Dispatch (`POST /api/v1/incidents/{id}/approval`, `.../tasks`, `.../cancel`)**: Authenticated supervisor approval (`APPROVED`) immediately dispatches a response task (`IN_PROGRESS`); rejection transitions to `REJECTED`, and `.../cancel` moves cancellable states to `CANCELLED`. Non-`APPROVED` task creation requests are rejected.
5. **Resolution & Evidence (`POST /api/v1/incidents/{id}/resolve`, `POST /api/v1/evidence/upload/{id}`, `POST /api/v1/evidence/upload-json/{id}`, `GET /api/v1/evidence/presigned-url`)**: Authenticated resolution update records clearance notes and optional S3 evidence key (`RESOLVED`).
6. **Verification (`POST /api/v1/incidents/{id}/verify`, `.../redispatch`, `.../override-verify`)**: Requires explicit culvert flow rate and residual depth readings; passing checks move to `VERIFIED`, failures route to `NEEDS_HUMAN_REVIEW` where supervisors can re-dispatch (`IN_PROGRESS`) or manually override (`VERIFIED`, labeled `manual override`).
7. **Cold Archive (`POST /api/v1/incidents/{id}/archive`)**: Serializes terminal incidents (`VERIFIED`, `CANCELLED`, `REJECTED`) to `archives/<incident_id>.json` in S3 and removes them from the hot operational table (`GET /api/v1/incidents/{id}` returns `404` thereafter).

---

## Configuration & Environment Variables

Never commit real credentials or environment secrets to source control.

### Backend Environment Variables
| Variable | Default | Description |
|---|---|---|
| `STORAGE_BACKEND` | `dynamodb` | Persistence backend: `sqlite` (local) or `dynamodb` (AWS) |
| `DATABASE_PATH` | `monsoon_sentinel.db` | Local SQLite database file path (ignored by git) |
| `DYNAMODB_TABLE_NAME` | `monsoon-sentinel-incidents` | DynamoDB table name (`pk`, `sk` schema) |
| `DYNAMODB_ENDPOINT_URL` | *(None)* | Optional custom endpoint for DynamoDB Local |
| `S3_BUCKET_NAME` | `monsoon-sentinel-evidence` | Private S3 bucket for `evidence/` and `archives/`. Takes precedence over the fallback `EVIDENCE_BUCKET`. Set this to your own bucket name; the default is only a placeholder. |
| `S3_ENDPOINT_URL` | *(None)* | Optional custom endpoint for local S3 emulators |
| `AWS_REGION` | `ap-south-1` | Target AWS region (falls back to `AWS_DEFAULT_REGION` if unset) |
| `ENVIRONMENT` | `dev` | Deployment environment (`dev`, `staging`, `prod`) |
| `USE_MOCK_SAGEMAKER` | `true` | Keeps inference in deterministic local mock mode |
| `SAGEMAKER_ENDPOINT_NAME` | `mock-monsoon-sagemaker-endpoint` | Placeholder endpoint name while in mock mode |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated CORS allowlist (wildcards rejected) |
| `SUPERVISOR_API_KEY` | `""` | Shared secret checked via `X-API-Key` / `Authorization: Bearer` on supervisor routes (fails closed if empty) |
| `ROOT_PATH` | `""` (`/Prod` in Lambda) | Stage prefix for API Gateway deployment |

On AWS, set these at deploy time: `sam deploy --parameter-overrides AllowedOrigins=<origins> SupervisorApiKey=<key>`.
Generate a key with `openssl rand -hex 24`.

### Frontend Environment Variables
| Variable | Default | Description |
|---|---|---|
| `VITE_API_BASE_URL` | `""` | Deployed API Gateway URL (e.g. `https://<api-id>.execute-api.<region>.amazonaws.com/Prod`). Defaults to `/api/v1` for local Vite proxy. |
| `VITE_SUPERVISOR_API_KEY` | `""` | Supervisor API key sent as `X-API-Key`. **Embedded in the public JS bundle, so anyone who loads the site can read it.** Demo-level protection only; use per-user auth (e.g. Cognito) for production. |

---

## AWS SAM Backend Deployment

Prerequisites: The DynamoDB table (partition key `pk` string, sort key `sk` string), the S3 bucket, and the Lambda execution role are not created by the template. Create them first and pass their names as parameters. `sam build --use-container` requires Docker. With `STORAGE_BACKEND=sqlite`, evidence upload, signed URLs, and archive still need S3 (or an emulator via `S3_ENDPOINT_URL`).

Infrastructure and narrowed runtime permissions are defined in [`template.yaml`](template.yaml). Permissions are scoped to `dynamodb:GetItem`, `PutItem`, `DeleteItem`, and `Scan` on the target table, `s3:ListBucket` and `s3:GetBucketLocation` on the target bucket, `s3:PutObject` on `evidence/*` and `archives/*`, and `s3:GetObject` on `evidence/*`, with no SageMaker endpoint invocation while mock mode is enabled.

```bash
# Build Lambda package
sam build --use-container --template-file template.yaml

# Deploy stack with environment parameters
sam deploy \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    Environment=dev \
    DynamoDBTableName=<your-table-name> \
    EvidenceBucketName=<your-bucket-name> \
    LambdaRoleName=<your-lambda-role-name> \
    AllowedOrigins=https://<your-frontend-domain> \
    SupervisorApiKey=<your-supervisor-secret>
```

---

## Verified Deployment

Deployed with AWS SAM and smoke-tested against the live API on `<DATE>`.

| Check | Result |
|---|---|
| Health endpoint | `200` |
| Public citizen report submission | Incident created as `NEW` |
| Supervisor routes without API key | `401` |
| Supervisor approval with API key | `200` |
| Task dispatch after approval | `200` |
| Evidence upload (multipart via API Gateway) | `200`, stored object matches original SHA-256 |
| Presigned URL for a key not owned by an incident | `400` |
| Resolve, verify, archive with API key | `200` |
| Out-of-order transition rejected | `400` |

Inference is a deterministic mock, and weather and sensor data are synthetic.

---

## Deploying Frontend to AWS Amplify Hosting

Build configurations are provided in [`amplify.yml`](amplify.yml) and [`frontend/amplify.yml`](frontend/amplify.yml):

1. Open **AWS Amplify Console** -> **Create new app** -> **Host web app**.
2. Connect your Git repository (`<your-git-org>/<your-repo-name>`) and select your target branch.
3. Configure environment variables:
   - `VITE_API_BASE_URL`: `https://<your-api-id>.execute-api.<region>.amazonaws.com/Prod`
   - `VITE_SUPERVISOR_API_KEY`: `<your-supervisor-secret>` (if supervisor actions are operated from the UI)
4. Save and deploy.

---

## Running Locally & Testing

### Backend (Local SQLite Mode)
```powershell
cd backend
pip install -r requirements.txt
$env:STORAGE_BACKEND="sqlite"
$env:SUPERVISOR_API_KEY="local-dev-key"
python -m uvicorn app.api.main:app --port 8000 --reload
```

- API Docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/`

### Frontend
```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

### Run Automated Test Suite & Production Build
```powershell
# Backend tests (from repo root)
pytest

# Frontend production bundle
cd frontend
npm run build
```

---

## Known Limitations

- **Shared supervisor API key**: Supervisor auth uses a single shared key (`SUPERVISOR_API_KEY`) with no per-user identity. In the hosted UI, `VITE_SUPERVISOR_API_KEY` is embedded in the client JS bundle, so it provides demo-level protection only.
- **DynamoDB table scan**: Incident listing uses DynamoDB `Scan` (no secondary indexes).
- **Synthetic environmental telemetry**: Weather, rainfall, and culvert sensor readings are synthetic.
- **Mock AI inference**: Inference runs as a deterministic local mock; Amazon SageMaker is not deployed.
- **No frontend automated tests**: The React frontend has a Vite build check and linter configuration, with no automated test suite.
