import os
import tempfile
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

import app.db.sqlite_repository as db_module
import app.services.s3_storage as s3_module
from app.api.main import app
from app.core.config import parse_allowed_origins
from app.core.exceptions import SageMakerInvocationError
from app.db.sqlite_repository import SqliteIncidentRepository
from app.services.s3_storage import S3StorageService

TEST_SUPERVISOR_KEY = "unit-test-supervisor-secret"


@pytest.fixture
def client(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    test_repo = SqliteIncidentRepository(path)
    db_module._default_repo = test_repo
    monkeypatch.setenv("SUPERVISOR_API_KEY", TEST_SUPERVISOR_KEY)

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c

    try:
        os.remove(path)
    except Exception:
        pass


def _create_sample_incident(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/incidents",
        json={
            "reporter_name": "Citizen Reporter",
            "reporter_phone": "000-000-0000",
            "ward_id": "WARD-SEC-01",
            "ward_name": "Security Test Ward",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "drain_blockage_level": "SEVERE",
            "water_depth_cm": 30.0,
            "description": "Blocked culvert at main road intersection.",
            "landmark": "Main Junction",
        },
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_parse_allowed_origins_filters_wildcard():
    assert parse_allowed_origins("*") == []
    assert parse_allowed_origins(" https://example.com/ , *, http://localhost:5173 ") == [
        "https://example.com",
        "http://localhost:5173",
    ]


def test_cors_preflight_allowlist(client):
    allowed_resp = client.options(
        "/api/v1/incidents",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert allowed_resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert allowed_resp.headers.get("access-control-allow-origin") != "*"

    disallowed_resp = client.options(
        "/api/v1/incidents",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert disallowed_resp.headers.get("access-control-allow-origin") is None


def test_citizen_incident_submission_remains_public(client):
    inc_id = _create_sample_incident(client)
    assert inc_id.startswith("INC-")


@pytest.mark.parametrize(
    "suffix,payload",
    [
        ("approval", {"approved": True, "reviewer": "Sup", "rationale": "Authorized"}),
        ("tasks", None),
        ("resolve", {"resolution_notes": "Cleared culvert blockage."}),
        ("verify", {"sensor_flow_rate_lps": 70.0, "post_clearance_depth_cm": 1.0}),
        ("redispatch", {"reason": "Need secondary desilting.", "reviewer": "Sup"}),
        ("override-verify", {"rationale": "Manual check passed.", "reviewer": "Sup"}),
        ("cancel", {"reason": "Duplicate report.", "reviewer": "Sup"}),
        ("archive", None),
    ],
)
def test_supervisor_routes_reject_unauthorized_requests(client, monkeypatch, suffix, payload):
    inc_id = _create_sample_incident(client)
    url = f"/api/v1/incidents/{inc_id}/{suffix}"

    # 1. Missing credentials -> 401
    no_auth_resp = client.post(url, json=payload) if payload is not None else client.post(url)
    assert no_auth_resp.status_code == 401

    # 2. Invalid X-API-Key -> 403
    bad_key_resp = (
        client.post(url, json=payload, headers={"X-API-Key": "wrong-key"})
        if payload is not None
        else client.post(url, headers={"X-API-Key": "wrong-key"})
    )
    assert bad_key_resp.status_code == 403

    # 3. Invalid Authorization Bearer -> 403
    bad_bearer_resp = (
        client.post(url, json=payload, headers={"Authorization": "Bearer wrong-key"})
        if payload is not None
        else client.post(url, headers={"Authorization": "Bearer wrong-key"})
    )
    assert bad_bearer_resp.status_code == 403

    # 4. Empty server-side SUPERVISOR_API_KEY fails closed -> 403
    monkeypatch.setenv("SUPERVISOR_API_KEY", "")
    unconfigured_resp = (
        client.post(url, json=payload, headers={"X-API-Key": TEST_SUPERVISOR_KEY})
        if payload is not None
        else client.post(url, headers={"X-API-Key": TEST_SUPERVISOR_KEY})
    )
    assert unconfigured_resp.status_code == 403


def test_supervisor_routes_accept_valid_credentials(client):
    inc_id = _create_sample_incident(client)
    resp = client.post(
        f"/api/v1/incidents/{inc_id}/cancel",
        json={"reason": "Closed after verification.", "reviewer": "Supervisor"},
        headers={"Authorization": f"Bearer {TEST_SUPERVISOR_KEY}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "CANCELLED"


def test_presigned_url_rejects_arbitrary_keys_and_allows_owned_key(client):
    with mock_aws():
        s3 = S3StorageService(
            bucket_name="monsoon-sentinel-evidence",
            region_name="ap-south-1",
        )
        s3._ensure_bucket_exists()
        s3_module._s3_storage_service = s3

        inc_id = _create_sample_incident(client)
        upload_resp = client.post(
            f"/api/v1/evidence/upload/{inc_id}",
            files={"file": ("flood_drain.jpg", b"fake-jpeg-bytes", "image/jpeg")},
            data={"attach_to_task": "false"},
        )
        assert upload_resp.status_code == 200
        owned_key = upload_resp.json()["s3_key"]

        # Owned key belonging to existing incident -> 200
        ok_resp = client.get("/api/v1/evidence/presigned-url", params={"s3_key": owned_key})
        assert ok_resp.status_code == 200
        assert "presigned_url" in ok_resp.json()

        # Arbitrary non-evidence prefix -> 400
        archive_resp = client.get(
            "/api/v1/evidence/presigned-url",
            params={"s3_key": f"archives/{inc_id}.json"},
        )
        assert archive_resp.status_code == 400

        # Path traversal attempt -> 400
        traversal_resp = client.get(
            "/api/v1/evidence/presigned-url",
            params={"s3_key": f"evidence/{inc_id}/../secrets.txt"},
        )
        assert traversal_resp.status_code == 400

        # Non-existent incident -> 404
        missing_inc_resp = client.get(
            "/api/v1/evidence/presigned-url",
            params={"s3_key": "evidence/INC-NOTFOUND/photo.jpg"},
        )
        assert missing_inc_resp.status_code == 404

        # Arbitrary unattached key under existing incident -> 403
        unowned_resp = client.get(
            "/api/v1/evidence/presigned-url",
            params={"s3_key": f"evidence/{inc_id}/unattached_arbitrary.jpg"},
        )
        assert unowned_resp.status_code == 403


def test_error_responses_do_not_leak_raw_exceptions(client):
    inc_id = _create_sample_incident(client)

    # Cancel so it is in a terminal state eligible for archiving
    cancel_resp = client.post(
        f"/api/v1/incidents/{inc_id}/cancel",
        json={"reason": "Ready to archive.", "reviewer": "Supervisor"},
        headers={"X-API-Key": TEST_SUPERVISOR_KEY},
    )
    assert cancel_resp.status_code == 200

    # Simulate internal exception during archive containing sensitive stack/ARN string
    with patch.object(
        S3StorageService,
        "upload_archive",
        side_effect=RuntimeError("internal-secret-arn-000000000000-trace"),
    ):
        s3_module._s3_storage_service = S3StorageService(
            bucket_name="monsoon-sentinel-evidence",
            region_name="ap-south-1",
        )
        arch_resp = client.post(
            f"/api/v1/incidents/{inc_id}/archive",
            headers={"X-API-Key": TEST_SUPERVISOR_KEY},
        )
        assert arch_resp.status_code == 500
        assert "internal-secret-arn" not in arch_resp.text
        assert "000000000000" not in arch_resp.text

    # Simulate SageMakerInvocationError containing raw botocore message
    with patch(
        "app.api.routes.workflow.IncidentService.analyze_risk",
        side_effect=SageMakerInvocationError(
            "secret-internal-endpoint",
            "botocore-secret-credential-trace",
        ),
    ):
        sm_resp = client.post(f"/api/v1/incidents/{inc_id}/analyze")
        assert sm_resp.status_code == 502
        assert "botocore-secret-credential-trace" not in sm_resp.text
        assert "secret-internal-endpoint" not in sm_resp.text
