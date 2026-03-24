import pytest
from httpx import AsyncClient
from app.main import app


@pytest.mark.asyncio
async def test_health_endpoint():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_upload_requires_at_least_one_file():
    async with AsyncClient(app=app, base_url="http://test") as client:
        # Send no files — FastAPI raises 422 for missing required body field
        res = await client.post("/api/upload?company_id=1")
        assert res.status_code == 422


@pytest.mark.asyncio
async def test_upload_returns_session_id_and_classification():
    async with AsyncClient(app=app, base_url="http://test") as client:
        files = [
            ("files", ("salary.xlsx", b"fake", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ]
        res = await client.post("/api/upload?company_id=1", files=files)
        assert res.status_code == 200
        data = res.json()
        assert "session_id" in data
        assert len(data["session_id"]) == 36   # UUID format
        assert data["status"] == "uploaded"
        assert len(data["uploads"]) == 1
        assert "doc_type" in data["uploads"][0]


@pytest.mark.asyncio
async def test_status_endpoint_returns_processing():
    async with AsyncClient(app=app, base_url="http://test") as client:
        # Upload files first
        files = [
            ("files", ("s.xlsx", b"x", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ]
        upload_res = await client.post("/api/upload?company_id=1", files=files)
        session_id = upload_res.json()["session_id"]

        # Check status
        status_res = await client.get(f"/api/upload/{session_id}/status")
        assert status_res.status_code == 200
        assert status_res.json()["status"] in ("idle", "processing", "complete", "failed")


@pytest.mark.asyncio
async def test_status_404_for_unknown_session():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/api/upload/nonexistent-session/status")
        assert res.status_code == 404


@pytest.mark.asyncio
async def test_get_rules_for_company():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/api/rules/1")
        assert res.status_code == 200
        rules = res.json()
        assert isinstance(rules, list)
        # Seeded rules should be present if seed.py was run
        if rules:
            assert "rule_key" in rules[0]
            assert "is_active" in rules[0]


@pytest.mark.asyncio
async def test_report_404_before_pipeline():
    async with AsyncClient(app=app, base_url="http://test") as client:
        res = await client.get("/api/report/fake-session-12345")
        assert res.status_code == 404
