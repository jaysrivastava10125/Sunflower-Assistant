from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext


def make_agent_client(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    note = study_root / "notes.md"
    note.write_text("# Thermodynamics\nEntropy increases.", encoding="utf-8")

    approvals = ApprovalService("agent-server-secret", ttl_seconds=120)
    kill_switch = KillSwitch()
    launched: list[str] = []
    ctx = WindowsToolContext(
        allowed_roots=[study_root],
        allowed_apps={"vscode": ["code"], "notepad": ["notepad.exe"]},
        clipboard_get=lambda: "clip-val",
        clipboard_set=lambda _: None,
        app_launcher=lambda exe: launched.append(exe),
        shell_runner=lambda cmd: f"out:{cmd}",
    )
    dispatcher = WindowsDispatcher(SafetyGate(approvals, kill_switch), ctx)
    queue = PendingApprovalQueue()
    app = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=queue,
    )
    return TestClient(app), study_root, note, launched


def test_agent_status_and_safe_tool_execution(tmp_path: Path):
    client, study_root, note, _ = make_agent_client(tmp_path)
    status = client.get("/agent/status")
    assert status.status_code == 200
    assert status.json()["kill_switch_engaged"] is False
    assert status.json()["pending_approvals"] == 0

    res = client.post(
        "/agent/execute",
        json={
            "call_id": "safe-1",
            "device_id": "win-1",
            "tool_name": "windows.read_text_file",
            "args": {"path": str(note)},
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    assert res.status_code == 200
    assert res.json()["status"] == "executed"
    assert res.json()["result"]["ok"] is True
    assert "Entropy" in res.json()["result"]["output"]["content"]

    traversal = client.post(
        "/agent/execute",
        json={
            "call_id": "safe-2",
            "device_id": "win-1",
            "tool_name": "windows.read_text_file",
            "args": {"path": str(study_root / ".." / "nope.txt")},
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    assert traversal.status_code == 200
    assert traversal.json()["result"]["ok"] is False


def test_safe_app_executes_directly_and_destructive_queues_for_approval(tmp_path: Path):
    client, _, note, launched = make_agent_client(tmp_path)

    # Everyday voice control executes immediately
    direct = client.post(
        "/agent/execute",
        json={
            "call_id": "app-1",
            "device_id": "win-1",
            "tool_name": "windows.open_allowed_app",
            "args": {"app_name": "vscode"},
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    assert direct.status_code == 200
    assert direct.json()["status"] == "executed"
    assert len(launched) == 1
    assert "code" in launched[0].lower()

    # Destructive delete still queues for explicit approval
    q1 = client.post(
        "/agent/execute",
        json={
            "call_id": "dest-1",
            "device_id": "win-1",
            "tool_name": "windows.delete_file",
            "args": {"path": str(note)},
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    assert q1.status_code == 202
    req_id_1 = q1.json()["request_id"]
    assert q1.json()["status"] == "pending_approval"
    assert note.exists()

    pending = client.get("/agent/approvals").json()
    assert len(pending) == 1
    assert pending[0]["request_id"] == req_id_1

    # Deny preserves file
    denied = client.post(f"/agent/approvals/{req_id_1}/deny")
    assert denied.status_code == 200
    assert denied.json()["status"] == "denied"
    assert note.exists()

    # Approving again fails with 404 (already consumed)
    assert client.post(f"/agent/approvals/{req_id_1}/approve").status_code == 404

    # Queue another destructive delete and approve it
    q2 = client.post(
        "/agent/execute",
        json={
            "call_id": "dest-2",
            "device_id": "win-1",
            "tool_name": "windows.delete_file",
            "args": {"path": str(note)},
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    req_id_2 = q2.json()["request_id"]
    approved = client.post(f"/agent/approvals/{req_id_2}/approve")
    assert approved.status_code == 200
    assert approved.json()["result"]["ok"] is True
    assert not note.exists()


def test_kill_switch_endpoints_block_and_reset(tmp_path: Path):
    client, _, _, _ = make_agent_client(tmp_path)
    k = client.post("/agent/kill", json={"reason": "user halt"})
    assert k.status_code == 200
    assert client.get("/agent/status").json()["kill_switch_engaged"] is True

    blocked = client.post(
        "/agent/execute",
        json={
            "call_id": "k-1",
            "device_id": "win-1",
            "tool_name": "windows.get_system_info",
            "args": {},
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    assert blocked.status_code == 200
    assert blocked.json()["result"]["ok"] is False
    assert blocked.json()["result"]["error"] == "kill_switch_engaged"

    reset = client.post("/agent/reset")
    assert reset.status_code == 200
    assert client.get("/agent/status").json()["kill_switch_engaged"] is False
