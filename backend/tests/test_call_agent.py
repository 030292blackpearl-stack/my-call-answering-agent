"""End-to-end tests for CallAnsweringAgent backend, AI engine, MMI codes, and telephony."""

import base64
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import create_app
from app.telephony.exotel import normalize_exotel_pcm_chunks


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Provide an isolated FastAPI TestClient backed by a fresh SQLite DB in local AI mode."""
    monkeypatch.setenv("AI_PROVIDER", "local")
    db_file = tmp_path / "test_calls.db"
    application = create_app(db_path=str(db_file))
    return TestClient(application)


def test_health_and_settings_roundtrip(client: TestClient) -> None:
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    patch_res = client.patch(
        "/api/settings",
        json={"owner_name": "Aarav", "callback_eta": "20 minutes", "carrier": "airtel", "ai_provider": "local"},
    )
    assert patch_res.status_code == 200
    data = patch_res.json()
    assert data["owner_name"] == "Aarav"
    assert data["callback_eta"] == "20 minutes"
    assert data["carrier"] == "airtel"

    ai_test = client.post("/api/ai/test")
    assert ai_test.status_code == 200
    assert ai_test.json()["ok"] is True
    assert ai_test.json()["provider"] == "local"


def test_carrier_mmi_code_generation(client: TestClient) -> None:
    res = client.get("/api/mmi?carrier=jio&virtual_number=%2B918047123456&ring_timeout_seconds=15")
    assert res.status_code == 200
    body = res.json()
    assert body["carrier_name"] == "Reliance Jio"
    codes = {c["code"] for c in body["activate_codes"]}
    assert "*61*+918047123456**15#" in codes
    assert "*67*+918047123456#" in codes
    assert "*62*+918047123456#" in codes
    assert body["deactivate_all_code"] == "##002#"


def test_simulated_call_callback_greeting_and_delivery_screening(client: TestClient) -> None:
    client.patch("/api/settings", json={"owner_name": "Padam", "callback_eta": "sometime", "language": "English"})

    start_res = client.post(
        "/api/calls/simulate",
        json={"caller_number": "+919820011223", "trigger_reason": "no_answer"},
    )
    assert start_res.status_code == 200
    start_data = start_res.json()
    greeting = start_data["assistant_greeting"]
    assert "Padam" in greeting
    assert "not able to attend your call right now" in greeting
    assert "call you back in sometime" in greeting

    call_id = start_data["call"]["id"]
    turn_res = client.post(
        f"/api/calls/{call_id}/utterance",
        json={"text": "Hi, my name is Ramesh from Amazon Delivery. I have a parcel at your gate."},
    )
    assert turn_res.status_code == 200
    turn_data = turn_res.json()
    assert turn_data["call"]["caller_name"] == "Ramesh"
    assert turn_data["call"]["category"] == "Delivery"
    assert "parcel at your gate" in turn_data["call"]["caller_purpose"].lower()
    assert "Ramesh told me" in turn_data["call"]["owner_report"]
    assert "gate" in turn_data["assistant_reply"].lower()


def test_multilingual_hindi_hinglish_and_dynamic_purpose_probing(client: TestClient) -> None:
    # 1. Hinglish greeting and multi-turn probing (name only -> vague -> specific purpose)
    client.patch(
        "/api/settings",
        json={"owner_name": "Padam", "callback_eta": "15 minutes", "language": "Hinglish", "auto_detect_language": True},
    )
    start_hi = client.post(
        "/api/calls/simulate",
        json={"caller_number": "+919900112233", "trigger_reason": "no_answer"},
    ).json()
    assert "call attend nahi kar pa rahe" in start_hi["assistant_greeting"]
    call_id = start_hi["call"]["id"]

    # Caller gives name only -> AI dynamically asks for specific purpose
    t1 = client.post(f"/api/calls/{call_id}/utterance", json={"text": "Hi, main Rohit bol raha hoon."}).json()
    assert t1["call"]["caller_name"] == "Rohit"
    assert t1["call"]["caller_purpose"] == ""
    assert "purpose" in t1["assistant_reply"].lower() or "kaam" in t1["assistant_reply"].lower()

    # Caller gives vague phrase -> AI asks for concrete detail
    t2 = client.post(f"/api/calls/{call_id}/utterance", json={"text": "Ek kaam tha"}).json()
    assert t2["call"]["caller_purpose"] == ""
    assert "specific" in t2["assistant_reply"].lower() or "detail" in t2["assistant_reply"].lower()

    # Caller gives specific purpose -> AI captures caller_purpose and reports it to owner
    t3 = client.post(
        f"/api/calls/{call_id}/utterance",
        json={"text": "Aaj shaam 7 baje cricket khelne chalna hai, confirm karna tha."},
    ).json()
    assert "cricket khelne" in t3["call"]["caller_purpose"].lower()
    assert "Rohit told me they called regarding" in t3["call"]["owner_report"]
    assert "cricket" in t3["assistant_reply"].lower()

    # 2. Hindi (Devanagari) mode
    client.patch("/api/settings", json={"language": "Hindi"})
    start_hindi = client.post(
        "/api/calls/simulate",
        json={"caller_number": "+919811223344", "trigger_reason": "busy_declined"},
    ).json()
    assert "वापस कॉल करेंगे" in start_hindi["assistant_greeting"]
    hindi_turn = client.post(
        f"/api/calls/{start_hindi['call']['id']}/utterance",
        json={"text": "नमस्ते, मैं डॉ. वर्मा के क्लिनिक से बोल रही हूँ, कल आपकी अपॉइंटमेंट कन्फर्म करनी थी।"},
    ).json()
    assert "अपॉइंटमेंट" in hindi_turn["call"]["caller_purpose"]
    assert "अपॉइंटमेंट" in hindi_turn["call"]["owner_report"]
    assert "नोट कर लिया है" in hindi_turn["assistant_reply"] or "समझ गया" in hindi_turn["assistant_reply"]


def test_spam_detection_and_auto_hangup(client: TestClient) -> None:
    start = client.post(
        "/api/calls/simulate",
        json={"caller_number": "+911408889990", "trigger_reason": "busy_declined"},
    ).json()
    call_id = start["call"]["id"]

    turn = client.post(
        f"/api/calls/{call_id}/utterance",
        json={"text": "Hello sir, calling about a pre-approved personal loan and free credit card."},
    ).json()
    assert turn["call"]["is_spam"] is True
    assert turn["call"]["category"] == "Spam"
    assert turn["should_hangup"] is True
    assert turn["call"]["status"] == "spam_blocked"


def test_quick_reply_and_one_tap_takeover_flow(client: TestClient) -> None:
    start = client.post(
        "/api/calls/simulate",
        json={"caller_number": "+919900112233", "trigger_reason": "manual_delegate"},
    ).json()
    call_id = start["call"]["id"]

    qr = client.post(
        f"/api/calls/{call_id}/quick-reply",
        json={"instruction": "Ask them to leave the parcel at the gate"},
    )
    assert qr.status_code == 200
    assert "leave the parcel at the gate" in qr.json()["spoken_reply"]

    takeover = client.post(f"/api/calls/{call_id}/takeover")
    assert takeover.status_code == 200
    assert takeover.json()["status"] == "taken_over"

    owner_turn = client.post(
        f"/api/calls/{call_id}/owner-speak",
        json={"text": "Hi, I picked up now, go ahead."},
    )
    assert owner_turn.status_code == 200
    assert any(t["speaker"] == "owner" for t in owner_turn.json()["turns"])

    ended = client.post(f"/api/calls/{call_id}/end")
    assert ended.status_code == 200
    assert ended.json()["status"] == "completed"


def test_exotel_chunk_alignment_and_websocket_lifecycle(client: TestClient) -> None:
    chunks = normalize_exotel_pcm_chunks(b"\x01" * 100)
    assert len(chunks) == 1
    decoded = base64.b64decode(chunks[0])
    assert len(decoded) >= 3200
    assert len(decoded) % 320 == 0

    webhook = client.get("/webhooks/exotel/incoming?From=%2B919876543210&CallSid=ca_123")
    assert webhook.status_code == 200
    assert "/ws/telephony/exotel" in webhook.json()["stream_url"]

    with client.websocket_connect("/ws/telephony/exotel") as ws:
        ws.send_text(json.dumps({"event": "connected", "protocol": "1.0", "version": "1.0"}))
        ws.send_text(
            json.dumps(
                {
                    "event": "start",
                    "stream_sid": "stream_test_1",
                    "call": {"call_sid": "ca_exo_99", "from": "+919876543210", "to": "+918047000000"},
                }
            )
        )
        media_frame = json.loads(ws.receive_text())
        assert media_frame["event"] == "media"
        mark_frame = json.loads(ws.receive_text())
        assert mark_frame["event"] == "mark"

        ws.send_text(
            json.dumps(
                {
                    "event": "media",
                    "stream_sid": "stream_test_1",
                    "media": {
                        "payload": base64.b64encode(b"\x00" * 320).decode("ascii"),
                        "transcript": "Hi, this is Priya from HR regarding your interview.",
                    },
                }
            )
        )
        clear_frame = json.loads(ws.receive_text())
        assert clear_frame["event"] == "clear"
        ws.send_text(json.dumps({"event": "stop", "stream_sid": "stream_test_1"}))

    calls = client.get("/api/calls").json()
    exo_calls = [c for c in calls if c["external_call_sid"] == "ca_exo_99"]
    assert len(exo_calls) == 1
    assert exo_calls[0]["caller_name"] == "Priya"
    assert exo_calls[0]["category"] == "Work"
    assert exo_calls[0]["status"] == "completed"


def test_plivo_answer_and_transfer_xml(client: TestClient) -> None:
    resp = client.post("/webhooks/plivo/answer?From=%2B919800011122&CallUUID=plivo_uuid_1")
    assert resp.status_code == 200
    assert "application/xml" in resp.headers["content-type"]
    assert "<Stream bidirectional=\"true\"" in resp.text
    assert "abhi call attend nahi kar pa rahe" in resp.text

    tx = client.post("/webhooks/plivo/transfer?to=%2B919876543210")
    assert tx.status_code == 200
    assert "<Dial>+919876543210</Dial>" in tx.text
