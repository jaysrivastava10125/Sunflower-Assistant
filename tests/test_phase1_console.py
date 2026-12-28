import base64
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from sunflower_control_api.app import create_app
from sunflower_control_api.config import Settings


def _pair(client: TestClient, code: str = "pair-1") -> dict:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    ch = client.post("/pair/challenge").json()
    sig = base64.b64encode(priv.sign(ch["nonce"].encode("utf-8"))).decode("ascii")
    res = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": code,
            "device_name": "Console Browser",
            "platform": "windows",
            "public_key_b64": pub_b64,
            "signature_b64": sig,
        },
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_ui_console_serves_sunflower_html(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'ui.db').as_posix()}",
        jwt_secret="ui-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="pair-1",
    )
    client = TestClient(create_app(settings))
    res = client.get("/ui")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "Sunflower" in res.text
    assert "voiceRoom" in res.text
    assert "wakeMicSelect" in res.text
    assert "/pair/auto-local" in res.text
    assert "bootSunflower" in res.text
    assert "killBtn" in res.text
    # Unified single-screen design: no separate mode tabs
    assert 'class="tabs"' not in res.text


def test_auto_local_pair_allows_loopback_and_blocks_proxied_requests(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'auto.db').as_posix()}",
        jwt_secret="auto-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="pair-secret",
    )
    client = TestClient(create_app(settings))

    # Proxied / remote forwarded request must be rejected with 403
    proxied = client.post(
        "/pair/auto-local",
        headers={"X-Forwarded-For": "203.0.113.10"},
        json={"device_name": "Remote", "platform": "windows"},
    )
    assert proxied.status_code == 403

    # Direct loopback auto-pair works without sending pairing code
    ok = client.post(
        "/pair/auto-local",
        json={"device_name": "Local Sunflower", "platform": "windows"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["access_token"]
    assert body["device"]["platform"] == "windows"
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.get("/devices", headers=headers).status_code == 200


def test_study_concepts_flashcards_and_markdown_export_endpoints(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'export.db').as_posix()}",
        jwt_secret="export-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="pair-1",
    )
    client = TestClient(create_app(settings))
    headers = _pair(client)

    sess = client.post(
        "/study/sessions",
        json={"topic": "Graph Algorithms", "persona": "classic", "planned_minutes": 90},
        headers=headers,
    ).json()
    sid = sess["id"]

    client.post(
        f"/study/sessions/{sid}/turns",
        json={"role": "user", "text_transcript": "Compare BFS and DFS."},
        headers=headers,
    )
    concept = client.post(
        "/study/concepts",
        json={
            "subject": "Algorithms",
            "title": "BFS Shortest Path",
            "mastery_score": 85,
            "weak_notes": "Remember weighted graphs need Dijkstra",
        },
        headers=headers,
    )
    assert concept.status_code == 200
    cid = concept.json()["id"]

    card = client.post(
        "/study/flashcards",
        json={
            "concept_id": cid,
            "front": "When does BFS find the shortest path?",
            "back": "When all edges have equal (unweighted) cost.",
        },
        headers=headers,
    )
    assert card.status_code == 200

    due = client.get("/study/flashcards/due", headers=headers)
    assert due.status_code == 200
    assert len(due.json()) == 1

    review = client.post(
        f"/study/flashcards/{card.json()['id']}/review",
        json={"quality": 5},
        headers=headers,
    )
    assert review.status_code == 200
    assert review.json()["interval_days"] == 1

    exported = client.get(f"/study/sessions/{sid}/export", headers=headers)
    assert exported.status_code == 200
    md = exported.json()["markdown"]
    assert "# Sunflower Study Notes: Graph Algorithms" in md
    assert "Compare BFS and DFS." in md
    assert "BFS Shortest Path" in md
    assert "When does BFS find the shortest path?" in md


def test_websocket_events_accepts_and_receives_pair_event(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'ws.db').as_posix()}",
        jwt_secret="ws-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="pair-1",
    )
    client = TestClient(create_app(settings))
    with client.websocket_connect("/ws/events") as ws:
        _pair(client)
        event = ws.receive_json()
        assert event["type"] == "pair.confirmed"
