from __future__ import annotations

from fastapi.testclient import TestClient


def test_root_redirects_to_ui_and_health_works(tmp_path):
    from sunflower_control_api.app import create_app
    from sunflower_control_api.config import Settings

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'v.db').as_posix()}",
        jwt_secret="vercel-test-jwt-secret-key-at-least-32-bytes",
        pairing_code="test-pair",
    )
    client = TestClient(create_app(settings))
    res = client.get("/", follow_redirects=False)
    assert res.status_code in (302, 307)
    assert res.headers["location"] == "/ui"
    assert client.get("/health").json()["ok"] is True


def test_settings_uses_tmp_sqlite_on_vercel_when_no_database_url(monkeypatch):
    from sunflower_control_api.config import Settings

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("database_url", raising=False)
    cfg = Settings(_env_file=None)
    assert cfg.database_url == "sqlite:////tmp/sunflower.db"


def test_vercel_api_entrypoint_exports_fastapi_app(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'entry.db').as_posix()}")
    monkeypatch.setenv("SUNFLOWER_JWT_SECRET", "vercel-entry-secret-key-at-least-32-bytes")

    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("vercel_entry", Path("api/index.py"))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    client = TestClient(mod.app)
    assert client.get("/health").json()["ok"] is True
    assert client.get("/ui").status_code == 200
