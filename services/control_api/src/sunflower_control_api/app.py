"""FastAPI application factory for Sunflower control plane."""

from __future__ import annotations

import asyncio
import hmac
import secrets
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sunflower_control_api.auth import (
    decode_device_jwt,
    mint_device_jwt,
    verify_ed25519_signature,
)
from sunflower_control_api.config import Settings
from sunflower_control_api.db import create_session_factory, init_db
from sunflower_control_api.events import EventBus
from sunflower_control_api.livekit_tokens import (
    LiveKitNotConfiguredError,
    mint_livekit_token,
)
from sunflower_control_api.orm import AuditLog, Device, PairingChallenge
from sunflower_control_api.study_repo import StudyRepository
from sunflower_protocol.models import (
    DeviceCapabilities,
    DevicePlatform,
    StudyBeat,
    StudyPersona,
    enforce_platform_capabilities,
)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class PairConfirmRequest(BaseModel):
    challenge_id: str
    pairing_code: str
    device_name: str = Field(min_length=1, max_length=120)
    platform: DevicePlatform
    public_key_b64: str
    signature_b64: str
    capabilities: DeviceCapabilities | None = None


class AutoLocalPairRequest(BaseModel):
    device_name: str = Field(default="Local Sunflower Console", min_length=1, max_length=120)
    platform: DevicePlatform = DevicePlatform.WINDOWS


class LiveKitTokenRequest(BaseModel):
    room: str = Field(min_length=1, max_length=128)
    agent_name: str | None = "sunflower-voice"


class StudySessionCreateRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=240)
    persona: StudyPersona = StudyPersona.CLASSIC
    planned_minutes: int = Field(default=60, ge=5, le=240)
    active_file: str | None = None


class StudyTurnRequest(BaseModel):
    role: str = Field(min_length=1, max_length=32)
    text_transcript: str = Field(min_length=1)


class StudyCheckpointRequest(BaseModel):
    rolling_summary: str
    last_resumption_handle: str | None = None
    current_beat: StudyBeat
    active_file: str | None = None


class StudyCompleteRequest(BaseModel):
    final_summary: str


class FlashcardReviewRequest(BaseModel):
    quality: int = Field(ge=0, le=5)


class ConceptUpsertRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=240)
    mastery_score: int = Field(ge=0, le=100)
    weak_notes: str = ""


class FlashcardCreateRequest(BaseModel):
    concept_id: str = Field(min_length=1)
    front: str = Field(min_length=1)
    back: str = Field(min_length=1)


class MaterialIngestRequest(BaseModel):
    file_path: str = Field(min_length=1)
    title: str | None = None
    source_device: str = "windows"


def _serialize_device(device: Device) -> dict:
    return {
        "id": device.id,
        "name": device.name,
        "platform": device.platform,
        "capabilities": device.capabilities,
        "created_at": _as_utc(device.created_at).isoformat(),
        "revoked_at": _as_utc(device.revoked_at).isoformat() if device.revoked_at else None,
    }


def _record_audit(
    db: Session,
    action: str,
    device_id: str | None = None,
    risk_tier: str | None = None,
    detail: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            device_id=device_id,
            action=action,
            risk_tier=risk_tier,
            detail=detail or {},
        )
    )
    db.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    engine, session_factory = create_session_factory(cfg.database_url)
    init_db(engine)

    app = FastAPI(title="Sunflower Control API", version="0.1.0")
    app.state.settings = cfg
    app.state.study_roots = [Path(r"D:\study")]
    event_bus = EventBus()
    app.state.event_bus = event_bus
    ui_html_path = Path(__file__).parent / "ui" / "index.html"

    def get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    def require_active_device(
        authorization: str | None = Header(default=None),
        db: Session = Depends(get_db),
    ) -> Device:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing Bearer token",
            )
        token = authorization.removeprefix("Bearer ").strip()
        try:
            payload = decode_device_jwt(token, cfg.jwt_secret)
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            ) from exc

        device_id = payload.get("sub")
        device = db.get(Device, device_id) if isinstance(device_id, str) else None
        if device is None or device.revoked_at is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Device not active or revoked",
            )
        device.last_seen_at = datetime.now(UTC)
        db.commit()
        return device

    @app.get("/")
    def root() -> RedirectResponse:
        return RedirectResponse(url="/ui", status_code=307)

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "service": "sunflower-control-api"}

    @app.get("/favicon.ico")
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/ui", response_class=HTMLResponse)
    def ui_console() -> HTMLResponse:
        if not ui_html_path.exists():
            raise HTTPException(status_code=404, detail="Sunflower UI asset missing")
        return HTMLResponse(
            ui_html_path.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    @app.get("/ui/vendor/livekit-client.umd.min.js")
    def ui_livekit_js() -> FileResponse:
        js_path = ui_html_path.parent / "vendor" / "livekit-client.umd.min.js"
        if not js_path.exists():
            raise HTTPException(status_code=404, detail="livekit-client bundle missing")
        return FileResponse(js_path, media_type="application/javascript")

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        await websocket.accept()
        loop = asyncio.get_running_loop()
        event_bus.register(websocket, loop)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            event_bus.unregister(websocket)
        except Exception:
            event_bus.unregister(websocket)

    @app.post("/pair/challenge")
    def pair_challenge(db: Session = Depends(get_db)) -> dict:
        now = datetime.now(UTC)
        challenge = PairingChallenge(
            nonce=secrets.token_urlsafe(24),
            expires_at=now + timedelta(seconds=cfg.pairing_challenge_ttl_seconds),
        )
        db.add(challenge)
        db.commit()
        db.refresh(challenge)
        return {
            "challenge_id": challenge.id,
            "nonce": challenge.nonce,
            "expires_at": _as_utc(challenge.expires_at).isoformat(),
        }

    @app.post("/pair/confirm")
    def pair_confirm(req: PairConfirmRequest, db: Session = Depends(get_db)) -> dict:
        if not hmac.compare_digest(req.pairing_code, cfg.pairing_code):
            _record_audit(db, "pair.denied", detail={"reason": "bad_pairing_code"})
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid pairing code")

        challenge = db.get(PairingChallenge, req.challenge_id)
        now = datetime.now(UTC)
        if (
            challenge is None
            or challenge.used_at is not None
            or _as_utc(challenge.expires_at) < now
        ):
            _record_audit(db, "pair.denied", detail={"reason": "invalid_challenge"})
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired challenge")

        if not verify_ed25519_signature(
            req.public_key_b64,
            challenge.nonce.encode("utf-8"),
            req.signature_b64,
        ):
            _record_audit(db, "pair.denied", detail={"reason": "bad_signature"})
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Ed25519 signature")

        challenge.used_at = now
        effective_caps = enforce_platform_capabilities(req.platform, req.capabilities)
        device = Device(
            name=req.device_name,
            platform=req.platform.value,
            public_key_b64=req.public_key_b64,
            capabilities=effective_caps.model_dump(mode="json"),
        )
        db.add(device)
        db.commit()
        db.refresh(device)

        token = mint_device_jwt(device.id, device.platform, cfg.jwt_secret, cfg.jwt_ttl_seconds)
        _record_audit(db, "pair.confirmed", device_id=device.id, detail={"platform": device.platform})
        event_bus.publish(
            "pair.confirmed",
            {"device_id": device.id, "name": device.name, "platform": device.platform},
        )
        return {"access_token": token, "device": _serialize_device(device)}

    @app.post("/pair/auto-local")
    def pair_auto_local(
        req: AutoLocalPairRequest,
        request: Request,
        db: Session = Depends(get_db),
    ) -> dict:
        """Zero-click pairing strictly restricted to direct loopback (never proxied/remote)."""
        client_host = (request.client.host if request.client else "").strip().lower()
        has_proxy_hdr = bool(
            request.headers.get("x-forwarded-for") or request.headers.get("forwarded")
        )
        if has_proxy_hdr or client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            _record_audit(
                db,
                "pair.auto_local.denied",
                detail={"client_host": client_host, "proxied": has_proxy_hdr},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Auto-pairing is allowed only from local loopback",
            )

        effective_caps = enforce_platform_capabilities(req.platform, None)
        device = Device(
            name=req.device_name,
            platform=req.platform.value,
            public_key_b64="local-loopback",
            capabilities=effective_caps.model_dump(mode="json"),
        )
        db.add(device)
        db.commit()
        db.refresh(device)

        token = mint_device_jwt(device.id, device.platform, cfg.jwt_secret, cfg.jwt_ttl_seconds)
        _record_audit(
            db,
            "pair.confirmed",
            device_id=device.id,
            detail={"platform": device.platform, "mode": "auto_local"},
        )
        event_bus.publish(
            "pair.confirmed",
            {"device_id": device.id, "name": device.name, "platform": device.platform},
        )
        return {"access_token": token, "device": _serialize_device(device)}

    @app.get("/devices")
    def list_devices(
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> list[dict]:
        stmt = select(Device).where(Device.revoked_at.is_(None)).order_by(Device.created_at.asc())
        return [_serialize_device(d) for d in db.scalars(stmt)]

    @app.delete("/devices/{device_id}")
    def revoke_device(
        device_id: str,
        caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        target = db.get(Device, device_id)
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
        target.revoked_at = datetime.now(UTC)
        db.commit()
        _record_audit(db, "device.revoked", device_id=caller.id, detail={"target": device_id})
        event_bus.publish("device.revoked", {"device_id": device_id})
        return {"ok": True, "revoked_id": device_id}

    @app.post("/livekit/token")
    def create_livekit_token(
        req: LiveKitTokenRequest,
        caller: Device = Depends(require_active_device),
    ) -> dict:
        try:
            lk_token = mint_livekit_token(
                api_key=cfg.livekit_api_key,
                api_secret=cfg.livekit_api_secret,
                identity=caller.id,
                room=req.room,
                name=caller.name,
                ttl_seconds=cfg.livekit_token_ttl_seconds,
                agent_name=req.agent_name,
            )
        except LiveKitNotConfiguredError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="LiveKit credentials not configured in environment",
            ) from exc
        return {"url": cfg.livekit_url, "room": req.room, "token": lk_token}

    @app.get("/audit")
    def list_audit(
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> list[dict]:
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100)
        return [
            {
                "id": row.id,
                "device_id": row.device_id,
                "action": row.action,
                "risk_tier": row.risk_tier,
                "detail": row.detail,
                "created_at": _as_utc(row.created_at).isoformat(),
            }
            for row in db.scalars(stmt)
        ]

    @app.post("/study/sessions")
    def create_study_session(
        req: StudySessionCreateRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        session = StudyRepository(db).create_session(
            topic=req.topic,
            persona=req.persona,
            planned_minutes=req.planned_minutes,
            active_file=req.active_file,
        )
        return {
            "id": session.id,
            "topic": session.topic,
            "persona": session.persona,
            "planned_minutes": session.planned_minutes,
            "status": session.status,
            "current_beat": session.current_beat,
        }

    @app.get("/study/sessions")
    def list_study_sessions(
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> list[dict]:
        sessions = StudyRepository(db).list_sessions()
        return [
            {
                "id": s.id,
                "topic": s.topic,
                "persona": s.persona,
                "planned_minutes": s.planned_minutes,
                "status": s.status,
                "current_beat": s.current_beat,
                "rolling_summary": s.rolling_summary,
                "started_at": _as_utc(s.started_at).isoformat(),
            }
            for s in sessions
        ]

    @app.post("/study/concepts")
    def upsert_study_concept(
        req: ConceptUpsertRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        concept = StudyRepository(db).upsert_concept(
            subject=req.subject,
            title=req.title,
            mastery_score=req.mastery_score,
            weak_notes=req.weak_notes,
        )
        return {
            "id": concept.id,
            "subject": concept.subject,
            "title": concept.title,
            "mastery_score": concept.mastery_score,
            "weak_notes": concept.weak_notes,
        }

    @app.get("/study/concepts")
    def list_study_concepts(
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> list[dict]:
        return [
            {
                "id": c.id,
                "subject": c.subject,
                "title": c.title,
                "mastery_score": c.mastery_score,
                "weak_notes": c.weak_notes,
            }
            for c in StudyRepository(db).list_concepts()
        ]

    @app.post("/study/flashcards")
    def create_flashcard(
        req: FlashcardCreateRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        card = StudyRepository(db).add_flashcard(req.concept_id, req.front, req.back)
        return {
            "id": card.id,
            "concept_id": card.concept_id,
            "front": card.front,
            "back": card.back,
            "interval_days": card.interval_days,
            "due_at": _as_utc(card.due_at).isoformat(),
        }

    @app.get("/study/sessions/{session_id}/export")
    def export_study_session(
        session_id: str,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        repo = StudyRepository(db)
        session = repo.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Study session not found")
        turns = repo.list_turns(session_id)
        concepts = repo.list_concepts()
        cards = repo.list_flashcards()

        lines = [
            f"# Sunflower Study Notes: {session.topic}",
            "",
            f"- **Persona:** `{session.persona}`",
            f"- **Planned Duration:** {session.planned_minutes} min",
            f"- **Status:** {session.status}",
            "",
            "## Summary",
            (session.final_summary or session.rolling_summary or "Session in progress.").strip(),
            "",
            "## Concepts",
        ]
        if concepts:
            for c in concepts:
                note = f" — Review: {c.weak_notes}" if c.weak_notes else ""
                lines.append(f"- **{c.title}** ({c.subject}, mastery {c.mastery_score}%){note}")
        else:
            lines.append("- (none recorded)")

        lines.extend(["", "## Flashcards"])
        if cards:
            for card in cards:
                lines.append(f"- **Q:** {card.front}")
                lines.append(f"  **A:** {card.back}")
        else:
            lines.append("- (none generated)")

        lines.extend(["", "## Transcript Log"])
        if turns:
            for t in turns:
                lines.append(f"- **{t.role}:** {t.text_transcript}")
        else:
            lines.append("- (no turns recorded)")

        return {"session_id": session.id, "topic": session.topic, "markdown": "\n".join(lines) + "\n"}

    @app.post("/study/materials/ingest")
    def ingest_study_material(
        req: MaterialIngestRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        from sunflower_voice_brain.ingestion import ingest_material
        from sunflower_windows_agent.sandbox import PathAccessDenied, resolve_safe_path

        try:
            safe_path = resolve_safe_path(req.file_path, list(app.state.study_roots))
        except PathAccessDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not safe_path.exists() or not safe_path.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: {safe_path}")
        try:
            chunks = ingest_material(safe_path)
        except (ValueError, ImportError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        rows = StudyRepository(db).add_material_chunks(
            title=req.title or safe_path.name,
            file_path=str(safe_path),
            chunks=chunks,
            source_device=req.source_device,
        )
        return {"title": req.title or safe_path.name, "chunks_indexed": len(rows)}

    @app.get("/study/materials/search")
    def search_study_materials(
        q: str,
        limit: int = 5,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> list[dict]:
        rows = StudyRepository(db).search_materials(q, limit=limit)
        return [
            {
                "id": r.id,
                "title": r.title,
                "file_path": r.file_path,
                "chunk_text": r.chunk_text,
            }
            for r in rows
        ]

    @app.post("/study/sessions/{session_id}/turns")
    def add_study_turn(
        session_id: str,
        req: StudyTurnRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        repo = StudyRepository(db)
        if repo.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="Study session not found")
        turn = repo.append_turn(session_id, req.role, req.text_transcript)
        return {"id": turn.id, "session_id": turn.session_id, "role": turn.role}

    @app.post("/study/sessions/{session_id}/checkpoint")
    def checkpoint_study_session(
        session_id: str,
        req: StudyCheckpointRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        try:
            session = StudyRepository(db).update_checkpoint(
                session_id,
                req.rolling_summary,
                req.last_resumption_handle,
                req.current_beat,
                req.active_file,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"id": session.id, "current_beat": session.current_beat}

    @app.get("/study/sessions/{session_id}/resume")
    def resume_study_session(
        session_id: str,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        try:
            return StudyRepository(db).get_resume_context(session_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/study/sessions/{session_id}/complete")
    def complete_study_session(
        session_id: str,
        req: StudyCompleteRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        try:
            session = StudyRepository(db).complete_session(session_id, req.final_summary)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"id": session.id, "status": session.status, "final_summary": session.final_summary}

    @app.get("/study/flashcards/due")
    def get_due_flashcards(
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> list[dict]:
        cards = StudyRepository(db).list_due_flashcards()
        return [
            {
                "id": c.id,
                "concept_id": c.concept_id,
                "front": c.front,
                "back": c.back,
                "interval_days": c.interval_days,
                "due_at": _as_utc(c.due_at).isoformat(),
            }
            for c in cards
        ]

    @app.post("/study/flashcards/{card_id}/review")
    def review_flashcard(
        card_id: str,
        req: FlashcardReviewRequest,
        _caller: Device = Depends(require_active_device),
        db: Session = Depends(get_db),
    ) -> dict:
        try:
            card = StudyRepository(db).review_flashcard(card_id, req.quality)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "id": card.id,
            "ease_factor": card.ease_factor,
            "interval_days": card.interval_days,
            "due_at": _as_utc(card.due_at).isoformat(),
        }

    return app
