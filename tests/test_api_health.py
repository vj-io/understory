from fastapi.testclient import TestClient

from understory.api.main import app
from understory.config import Settings


def test_health_reports_degraded_without_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)      # a developer's .env must not decide this test
    body = TestClient(app).get("/api/healthz").json()
    assert body == {"status": "degraded", "db": False, "queue_depth": 0, "region": "kodagu", "policy_version": 1}
