import base64
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from sunflower_control_api.app import create_app
from sunflower_control_api.config import Settings


def make_keypair() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return priv, base64.b64encode(pub_raw).decode("ascii")


def sign_nonce(priv: Ed25519PrivateKey, nonce: str) -> str:
    return base64.b64encode(priv.sign(nonce.encode("utf-8"))).decode("ascii")


def make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        jwt_secret="test-jwt-secret-key-at-least-32-bytes-long",
        jwt_ttl_seconds=3600,
        pairing_code="sunflower-pair-123",
        livekit_url="",
        livekit_api_key="",
        livekit_api_secret="",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def pair_device(
    client: TestClient,
    name: str = "My iPhone",
    platform: str = "ios",
    pairing_code: str = "sunflower-pair-123",
    requested_caps: dict | None = None,
) -> tuple[dict, int]:
    priv, pub_b64 = make_keypair()
    ch_res = client.post("/pair/challenge")
    assert ch_res.status_code == 200
    challenge = ch_res.json()
    payload = {
        "challenge_id": challenge["challenge_id"],
        "pairing_code": pairing_code,
        "device_name": name,
        "platform": platform,
        "public_key_b64": pub_b64,
        "signature_b64": sign_nonce(priv, challenge["nonce"]),
    }
    if requested_caps is not None:
        payload["capabilities"] = requested_caps
    res = client.post("/pair/confirm", json=payload)
    return (res.json(), res.status_code)


def test_health_endpoint(tmp_path: Path):
    client = TestClient(create_app(make_settings(tmp_path)))
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["service"] == "sunflower-control-api"


def test_pair_flow_and_ios_capability_enforcement(tmp_path: Path):
    client = TestClient(create_app(make_settings(tmp_path)))
    body, status = pair_device(
        client,
        name="User iPhone",
        platform="ios",
        requested_caps={
            "screen_share": True,
            "remote_input": True,
            "shell_exec": True,
            "app_intents": True,
            "notifications": True,
            "voice_wake_word": False,
            "screen_mode": "full_control",
        },
    )
    assert status == 200
    token = body["access_token"]
    device = body["device"]
    assert device["capabilities"]["remote_input"] is False
    assert device["capabilities"]["shell_exec"] is False
    assert device["capabilities"]["screen_mode"] == "view_only"

    headers = {"Authorization": f"Bearer {token}"}
    devices_res = client.get("/devices", headers=headers)
    assert devices_res.status_code == 200
    assert len(devices_res.json()) == 1


def test_pair_rejects_bad_code_bad_signature_and_replay(tmp_path: Path):
    client = TestClient(create_app(make_settings(tmp_path)))
    _, bad_code_status = pair_device(client, pairing_code="wrong-code")
    assert bad_code_status == 401

    priv, pub_b64 = make_keypair()
    other_priv, _ = make_keypair()
    ch = client.post("/pair/challenge").json()
    bad_sig = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": "sunflower-pair-123",
            "device_name": "Bad",
            "platform": "android",
            "public_key_b64": pub_b64,
            "signature_b64": sign_nonce(other_priv, ch["nonce"]),
        },
    )
    assert bad_sig.status_code == 401

    good = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": "sunflower-pair-123",
            "device_name": "Good",
            "platform": "android",
            "public_key_b64": pub_b64,
            "signature_b64": sign_nonce(priv, ch["nonce"]),
        },
    )
    assert good.status_code == 200

    replay = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": "sunflower-pair-123",
            "device_name": "Replay",
            "platform": "android",
            "public_key_b64": pub_b64,
            "signature_b64": sign_nonce(priv, ch["nonce"]),
        },
    )
    assert replay.status_code == 401


def test_revoked_device_jwt_is_immediately_rejected(tmp_path: Path):
    client = TestClient(create_app(make_settings(tmp_path)))
    body, status = pair_device(client, name="Temp PC", platform="windows")
    assert status == 200
    token = body["access_token"]
    device_id = body["device"]["id"]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/devices", headers=headers).status_code == 200
    del_res = client.delete(f"/devices/{device_id}", headers=headers)
    assert del_res.status_code == 200

    # Same unexpired JWT must immediately fail with 401
    assert client.get("/devices", headers=headers).status_code == 401


def test_livekit_token_503_when_unconfigured_and_signed_when_configured(tmp_path: Path):
    (tmp_path / "u").mkdir(exist_ok=True)
    unconfigured = TestClient(create_app(make_settings(tmp_path / "u")))
    body, _ = pair_device(unconfigured, name="PC", platform="windows")
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    res = unconfigured.post("/livekit/token", json={"room": "study-1"}, headers=headers)
    assert res.status_code == 503

    (tmp_path / "c").mkdir(exist_ok=True)
    configured = TestClient(
        create_app(
            make_settings(
                tmp_path / "c",
                livekit_url="wss://sunflower.livekit.cloud",
                livekit_api_key="LK_TEST_KEY",
                livekit_api_secret="lk-test-secret-that-is-32-bytes-long",
            )
        )
    )
    body2, _ = pair_device(configured, name="PC", platform="windows")
    headers2 = {"Authorization": f"Bearer {body2['access_token']}"}
    res2 = configured.post("/livekit/token", json={"room": "study-1"}, headers=headers2)
    assert res2.status_code == 200
    decoded = jwt.decode(
        res2.json()["token"],
        "lk-test-secret-that-is-32-bytes-long",
        algorithms=["HS256"],
    )
    assert decoded["iss"] == "LK_TEST_KEY"
    assert decoded["sub"] == body2["device"]["id"]
    assert decoded["video"]["room"] == "study-1"
    assert decoded["roomConfig"]["agents"] == [{"agentName": "sunflower-voice"}]
    js_res = configured.get("/ui/vendor/livekit-client.umd.min.js")
    assert js_res.status_code == 200
    assert "javascript" in js_res.headers["content-type"]


def test_settings_from_env_reads_dotenv_file(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SUNFLOWER_PAIRING_CODE", raising=False)
    monkeypatch.delenv("LIVEKIT_URL", raising=False)
    (tmp_path / ".env").write_text(
        "SUNFLOWER_PAIRING_CODE=from-dotenv-999\nLIVEKIT_URL=wss://dotenv.livekit.cloud\n",
        encoding="utf-8",
    )
    loaded = Settings.from_env()
    assert loaded.pairing_code == "from-dotenv-999"
    assert loaded.livekit_url == "wss://dotenv.livekit.cloud"
