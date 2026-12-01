# Monsoon Sentinel — Urban Waterlogging Risk & Response System
**Serverless AWS API, Atomic Incident State Machine, and Municipal Operations Dashboard**

---

## Overview

**Monsoon Sentinel** is an urban drainage monitoring and incident response management application built for municipal flood operations. Citizens report street waterlogging or blocked storm drains, a deterministic risk engine scores severity using synthetic ward/weather inputs, an agent orchestrator guides triage, and human supervisors authorize dispatches, verify post-clearance readings, and archive closed incidents.

### Architecture & Implementation Reality
- **Serverless API Runtime**: Python 3.12 **FastAPI** application packaged as an **AWS Lambda** zip deployment via **AWS SAM** ([`template.yaml`](template.yaml)), adapted through **Mangum** behind **Amazon API Gateway** (Regional `/Prod` stage).
- **Pluggable Persistence**: Switch between **SQLite** (local development) and **Amazon DynamoDB** via `STORAGE_BACKEND="sqlite" | "dynamodb"`.
- **DynamoDB Key Schema & Concurrency**: Single-table schema with partition key `pk = INCIDENT#<id>` and sort key `sk = METADATA` (no secondary indexes such as `StatusIndex`; list operations use table `Scan`). Conditional `PutItem` expressions enforce atomic state transitions (`attribute_exists(pk) AND #st = :expected_st`) and atomic `APPROVED`-only response task dispatch (`attribute_exists(pk) AND #st = :approved_st AND (#has_task = :false_val OR attribute_not_exists(has_active_task))`).
- **Deterministic Mock Inference & Synthetic Telemetry**: AI risk scoring (`SageMakerInferenceAdapter`) runs strictly in deterministic mock mode (`USE_MOCK_SAGEMAKER=true`; no SageMaker endpoint is deployed). Environmental weather, rainfall gauges, ward drainage baselines, and post-clearance culvert sensor readings are synthetic/simulated data for demonstration and workflow testing.
- **Private Amazon S3 Storage**: Evidence uploads (`evidence/<incident_id>/...`) and archived closed incidents (`archives/<incident_id>.json`) are stored in a private encrypted S3 bucket (`AES256`). Access to evidence objects uses short-lived presigned `GetObject` URLs that are validated against an existing incident record before signing.
- **Security Controls**: CORS is restricted via `ALLOWED_ORIGINS` (no wildcard `*`), raw internal exception strings are sanitized before returning HTTP responses, and supervisor routes (`approval`, `tasks`, `resolve`, `verify`, `redispatch`, `override-verify`, `cancel`, `archive`) require `SUPERVISOR_API_KEY` (`X-API-Key` or `Authorization: Bearer`) while citizen report submission remains public.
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
2. **Environmental & Risk Evaluation**: Evaluates synthetic ward/weather baselines (`EnvironmentalDataService`), deterministic risk rules (`RiskEngine`), and mock SageMaker adjustment.
3. **Prioritization & Recommendation**: Ranks active incidents and prepares an action recommendation (`AWAITING_APPROVAL`).
4. **Supervisor Review & Task Dispatch (`POST /api/v1/incidents/{id}/approval`, `.../tasks`)**: Authenticated supervisor approval transitions the record and atomically dispatches a response task (`IN_PROGRESS`). Out-of-order task creation outside `APPROVED` is rejected.
5. **Resolution Submission (`POST /api/v1/incidents/{id}/resolve`)**: Authenticated update recording clearance notes and optional S3 evidence key (`RESOLVED`).
6. **Verification (`POST /api/v1/incidents/{id}/verify` or `.../override-verify`)**: Requires explicit culvert flow rate and residual depth readings; passing checks move to `VERIFIED`, failures route to `NEEDS_HUMAN_REVIEW` where supervisors can redispatch or manually override (labeled `manual override`).
7. **Cold Archive (`POST /api/v1/incidents/{id}/archive`)**: Serializes terminal incidents (`VERIFIED`, `CANCELLED`, `REJECTED`) to `archives/<incident_id>.json` in S3 and removes them from the hot operational table (`GET /incidents/{id}` returns `404` thereafter).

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
| `S3_BUCKET_NAME` / `EVIDENCE_BUCKET` | `monsoon-sentinel-evidence` | Private S3 bucket name for `evidence/` and `archives/` |
| `S3_ENDPOINT_URL` | *(None)* | Optional custom endpoint for local S3 emulators |
| `AWS_REGION` | `ap-south-1` | Target AWS region |
| `USE_MOCK_SAGEMAKER` | `true` | Keeps inference in deterministic local mock mode |
| `SAGEMAKER_ENDPOINT_NAME` | `mock-monsoon-sagemaker-endpoint` | Placeholder endpoint name while in mock mode |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated CORS allowlist (wildcards rejected) |
| `SUPERVISOR_API_KEY` | `""` | Shared secret checked via `X-API-Key` / `Authorization: Bearer` on supervisor routes (fails closed if empty) |
| `ROOT_PATH` | `""` (`/Prod` in Lambda) | Stage prefix for API Gateway deployment |

### Frontend Environment Variables
| Variable | Default | Description |
|---|---|---|
| `VITE_API_BASE_URL` | `""` | Deployed API Gateway URL (e.g. `https://<api-id>.execute-api.<region>.amazonaws.com/Prod`). Defaults to `/api/v1` for local Vite proxy. |
| `VITE_SUPERVISOR_API_KEY` | `""` | Optional supervisor API key forwarded as `X-API-Key` for supervisor dashboard actions |

---

## AWS SAM Backend Deployment

Infrastructure and least-privilege runtime permissions are defined in [`template.yaml`](template.yaml). Permissions are scoped to `dynamodb:GetItem`, `PutItem`, `DeleteItem`, and `Scan` on the target table, `s3:PutObject` on `evidence/*` and `archives/*`, and `s3:GetObject` on `evidence/*`, with no SageMaker endpoint invocation while mock mode is enabled.

```bash
# Build Lambda package
sam build

# Deploy stack with environment parameters
sam deploy \
  --parameter-overrides \
    Environment=dev \
    DynamoDBTableName=<your-table-name> \
    EvidenceBucketName=<your-bucket-name> \
    LambdaRoleName=<your-lambda-role-name> \
    AllowedOrigins=https://<your-frontend-domain> \
    SupervisorApiKey=<your-supervisor-secret>
```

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
