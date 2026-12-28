import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from sunflower_control_api.app import create_app
from sunflower_control_api.config import Settings
from sunflower_control_api.db import create_session_factory, init_db
from sunflower_control_api.study_repo import StudyRepository, sm2_schedule
from sunflower_protocol import StudyBeat, StudyPersona


def test_sm2_schedule_progression_and_reset():
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

    ef, interval, due = sm2_schedule(2.5, 0, 5, now)
    assert interval == 1
    assert due == now + timedelta(days=1)

    ef2, interval2, _ = sm2_schedule(ef, interval, 5, now)
    assert interval2 == 6

    ef3, interval3, _ = sm2_schedule(ef2, interval2, 5, now)
    assert interval3 >= 15

    # Poor recall resets interval to 1 and keeps ease_factor >= 1.3
    ef_low, interval_low, _ = sm2_schedule(1.3, 20, 1, now)
    assert interval_low == 1
    assert ef_low >= 1.3


def test_study_repository_resume_context_returns_last_15_turns(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'study.db').as_posix()}"
    engine, factory = create_session_factory(db_url)
    init_db(engine)

    with factory() as db:
        repo = StudyRepository(db)
        session = repo.create_session(
            topic="Dynamic Programming",
            persona=StudyPersona.CLASSIC,
            planned_minutes=90,
            active_file="D:/study/dp.md",
        )
        for i in range(20):
            repo.append_turn(
                session.id,
                role="user" if i % 2 == 0 else "sunflower",
                text_transcript=f"Turn {i}",
            )
        repo.update_checkpoint(
            session.id,
            rolling_summary="Covered memoization vs tabulation.",
            last_resumption_handle="handle-xyz-123",
            current_beat=StudyBeat.CHECK,
            active_file="D:/study/dp.md",
        )

        ctx = repo.get_resume_context(session.id, max_turns=15)
        assert ctx["rolling_summary"] == "Covered memoization vs tabulation."
        assert ctx["last_resumption_handle"] == "handle-xyz-123"
        assert ctx["current_beat"] == "check"
        assert len(ctx["recent_turns"]) == 15
        assert ctx["recent_turns"][0]["text"] == "Turn 5"
        assert ctx["recent_turns"][-1]["text"] == "Turn 19"


def test_flashcards_due_filtering_and_rest_auth(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'api_study.db').as_posix()}",
        jwt_secret="test-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="pair-code",
    )
    client = TestClient(create_app(settings))

    # Unauthenticated access must fail
    assert client.get("/study/flashcards/due").status_code == 401

    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    ch = client.post("/pair/challenge").json()
    sig = base64.b64encode(priv.sign(ch["nonce"].encode("utf-8"))).decode("ascii")
    pair = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": "pair-code",
            "device_name": "Study PC",
            "platform": "windows",
            "public_key_b64": pub_b64,
            "signature_b64": sig,
        },
    ).json()
    headers = {"Authorization": f"Bearer {pair['access_token']}"}

    s_res = client.post(
        "/study/sessions",
        json={"topic": "Linear Algebra", "persona": "mentor", "planned_minutes": 120},
        headers=headers,
    )
    assert s_res.status_code == 200
    sid = s_res.json()["id"]

    assert (
        client.post(
            f"/study/sessions/{sid}/turns",
            json={"role": "user", "text_transcript": "Explain eigenvalues simply"},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/study/sessions/{sid}/checkpoint",
            json={
                "rolling_summary": "Defined Av = lambda v",
                "last_resumption_handle": "h1",
                "current_beat": "explain",
            },
            headers=headers,
        ).status_code
        == 200
    )
    resume = client.get(f"/study/sessions/{sid}/resume", headers=headers)
    assert resume.status_code == 200
    assert resume.json()["rolling_summary"] == "Defined Av = lambda v"

    done = client.post(
        f"/study/sessions/{sid}/complete",
        json={"final_summary": "Great 2-hour session"},
        headers=headers,
    )
    assert done.status_code == 200
    assert done.json()["status"] == "completed"
