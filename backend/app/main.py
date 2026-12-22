"""FastAPI entrypoint for CallAnsweringAgent (Equal AI reverse-engineered clone)."""

import base64
import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .ai_engine import build_opening_greeting, resolve_provider_and_key, test_ai_connection
from .call_manager import CallManager
from .carrier_mmi import build_mmi_config
from .config import config
from .database import Database
from .models import (
    AgentSettings,
    AgentSettingsUpdate,
    CallRecord,
    MMIConfigResponse,
    QuickReplyRequest,
    SimulateCallCreate,
    SimulateCallerUtterance,
    TakeoverResponse,
)
from .telephony.exotel import (
    build_exotel_clear_event,
    build_exotel_mark_event,
    build_exotel_media_event,
    build_exotel_voicebot_response,
    normalize_exotel_pcm_chunks,
)
from .telephony.plivo import build_plivo_answer_xml, build_plivo_transfer_xml

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _resolve_ws_base(request: Request) -> str:
    """Resolve public wss:// base URL from PUBLIC_BASE_URL or incoming reverse-proxy headers."""
    configured = config.public_base_url.strip()
    if configured and "localhost" not in configured and "127.0.0.1" not in configured:
        return configured.replace("https://", "wss://").replace("http://", "ws://")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    ws_proto = "wss" if proto.split(",")[0].strip().lower() == "https" else "ws"
    return f"{ws_proto}://{host}"


def create_app(db_path: Optional[str] = None) -> FastAPI:
    """Create and configure the FastAPI application (supports isolated test DB paths)."""
    db = Database(db_path=db_path)
    manager = CallManager(db)

    application = FastAPI(
        title="Equal AI Clone — Call Answering Agent",
        version="1.0.0",
        description="Reverse-engineered Equal AI call screening backend with Exotel/Plivo & local simulator.",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.state.db = db
    application.state.manager = manager

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    async def serve_console() -> Response:
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return Response(content="CallAnsweringAgent API is running. Visit /docs for OpenAPI.", media_type="text/plain")

    @application.get("/health")
    async def health() -> dict[str, str]:
        current_settings = db.get_settings()
        active_ai, _ = resolve_provider_and_key(current_settings)
        return {
            "status": "ok",
            "ai_provider": active_ai,
            "telephony_provider": current_settings.telephony_provider,
        }

    # --- Settings & Carrier MMI Forwarding ---

    @application.get("/api/settings", response_model=AgentSettings)
    async def get_settings() -> AgentSettings:
        return db.get_settings()

    @application.patch("/api/settings", response_model=AgentSettings)
    async def update_settings(patch: AgentSettingsUpdate) -> AgentSettings:
        updated = db.update_settings(patch)
        await manager.broadcast("settings_updated", updated.model_dump())
        return updated

    @application.post("/api/ai/test")
    async def verify_ai_key() -> dict:
        return await test_ai_connection(db.get_settings())

    @application.get("/api/mmi", response_model=MMIConfigResponse)
    async def get_mmi_codes(
        carrier: Optional[str] = Query(default=None),
        virtual_number: Optional[str] = Query(default=None),
        ring_timeout_seconds: Optional[int] = Query(default=None, ge=5, le=30),
    ) -> MMIConfigResponse:
        settings = db.get_settings()
        return build_mmi_config(
            carrier_id=carrier or settings.carrier,
            virtual_number=virtual_number or settings.virtual_number,
            ring_timeout_seconds=ring_timeout_seconds or settings.ring_timeout_seconds,
        )

    # --- Call History & Live Call Control ---

    @application.get("/api/calls", response_model=list[CallRecord])
    async def list_calls(limit: int = Query(default=50, ge=1, le=200)) -> list[CallRecord]:
        return db.list_calls(limit=limit)

    @application.get("/api/calls/{call_id}", response_model=CallRecord)
    async def get_call(call_id: str) -> CallRecord:
        call = db.get_call(call_id)
        if not call:
            raise HTTPException(status_code=404, detail="Call not found")
        return call

    @application.delete("/api/calls/{call_id}")
    async def delete_call(call_id: str) -> dict[str, bool]:
        deleted = db.delete_call(call_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Call not found")
        return {"deleted": True}

    @application.post("/api/calls/simulate", response_model=dict)
    async def simulate_incoming_call(payload: SimulateCallCreate) -> dict:
        call, greeting = await manager.start_call(
            caller_number=payload.caller_number,
            trigger_reason=payload.trigger_reason,
            provider="simulator",
            caller_name=payload.caller_name_hint or "Unknown Caller",
        )
        return {"call": call.model_dump(), "assistant_greeting": greeting}

    @application.post("/api/calls/{call_id}/utterance", response_model=dict)
    async def simulate_caller_utterance(call_id: str, payload: SimulateCallerUtterance) -> dict:
        try:
            call, reply, should_hangup = await manager.handle_caller_utterance(call_id, payload.text)
        except KeyError:
            raise HTTPException(status_code=404, detail="Call not found")
        return {
            "call": call.model_dump(),
            "assistant_reply": reply,
            "should_hangup": should_hangup,
        }

    @application.post("/api/calls/{call_id}/quick-reply", response_model=dict)
    async def send_quick_reply(call_id: str, payload: QuickReplyRequest) -> dict:
        try:
            call, spoken = await manager.send_quick_reply(call_id, payload.instruction)
        except KeyError:
            raise HTTPException(status_code=404, detail="Call not found")
        return {"call": call.model_dump(), "spoken_reply": spoken}

    @application.post("/api/calls/{call_id}/takeover", response_model=TakeoverResponse)
    async def takeover_call(call_id: str) -> TakeoverResponse:
        try:
            call, transfer_ok, detail = await manager.takeover_call(call_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Call not found")
        return TakeoverResponse(
            call_id=call.id,
            status=call.status,
            transfer_initiated=transfer_ok,
            message=detail,
        )

    @application.post("/api/calls/{call_id}/owner-speak", response_model=CallRecord)
    async def owner_speak(call_id: str, payload: SimulateCallerUtterance) -> CallRecord:
        try:
            return await manager.owner_speak(call_id, payload.text)
        except KeyError:
            raise HTTPException(status_code=404, detail="Call not found")

    @application.post("/api/calls/{call_id}/end", response_model=CallRecord)
    async def end_call(call_id: str) -> CallRecord:
        try:
            return await manager.end_call(call_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Call not found")

    # --- Dashboard Real-Time WebSocket ---

    @application.websocket("/ws/dashboard")
    async def dashboard_websocket(ws: WebSocket) -> None:
        await manager.register_dashboard(ws)
        try:
            await ws.send_json(
                {
                    "type": "snapshot",
                    "payload": {
                        "settings": db.get_settings().model_dump(),
                        "calls": [c.model_dump() for c in db.list_calls(limit=25)],
                    },
                }
            )
            while True:
                # Keep connection alive and handle optional ping/commands
                raw = await ws.receive_text()
                if raw == "ping":
                    await ws.send_text("pong")
        except WebSocketDisconnect:
            await manager.unregister_dashboard(ws)
        except Exception:
            await manager.unregister_dashboard(ws)

    # --- Exotel Voicebot Applet Webhook & Bidirectional WebSocket ---

    @application.api_route("/webhooks/exotel/incoming", methods=["GET", "POST"])
    async def exotel_incoming(request: Request) -> dict:
        params = dict(request.query_params)
        if request.method == "POST":
            try:
                form = await request.form()
                params.update({k: str(v) for k, v in form.items()})
            except Exception:
                pass
        caller = params.get("From") or params.get("CallFrom") or "Unknown"
        call_sid = params.get("CallSid") or params.get("call_sid") or ""
        ws_base = _resolve_ws_base(request)
        return build_exotel_voicebot_response(
            wss_url=f"{ws_base}/ws/telephony/exotel?sample-rate=8000",
            custom_params={"caller": caller, "call_sid": call_sid},
        )

    @application.websocket("/ws/telephony/exotel")
    async def exotel_stream_ws(ws: WebSocket) -> None:
        await ws.accept()
        stream_sid = ""
        active_call_id: Optional[str] = None
        pcm_buffer = bytearray()

        try:
            while True:
                raw = await ws.receive_text()
                event = json.loads(raw)
                kind = event.get("event")

                if kind == "connected":
                    continue
                if kind == "start":
                    stream_sid = event.get("stream_sid", "")
                    call_meta = event.get("call", {})
                    caller = call_meta.get("from", "Unknown")
                    call_sid = call_meta.get("call_sid")
                    call, _ = await manager.start_call(
                        caller_number=caller,
                        trigger_reason="no_answer",
                        provider="exotel",
                        external_call_sid=call_sid,
                    )
                    active_call_id = call.id
                    # Send initial silence/greeting marker compliant with Exotel 320-byte framing
                    for b64_chunk in normalize_exotel_pcm_chunks(b"\x00" * 3200):
                        await ws.send_text(build_exotel_media_event(stream_sid, b64_chunk))
                    await ws.send_text(build_exotel_mark_event(stream_sid, "greeting_started"))

                elif kind == "media":
                    payload_b64 = event.get("media", {}).get("payload", "")
                    if payload_b64:
                        pcm_buffer.extend(base64.b64decode(payload_b64))
                    # Text transcript injection hook for hybrid ASR bridges
                    transcript_hint = event.get("media", {}).get("transcript")
                    if transcript_hint and active_call_id:
                        await ws.send_text(build_exotel_clear_event(stream_sid))
                        _, _, should_hangup = await manager.handle_caller_utterance(active_call_id, transcript_hint)
                        if should_hangup:
                            await manager.end_call(active_call_id)
                            break

                elif kind == "dtmf" and active_call_id:
                    digit = event.get("dtmf", {}).get("digit", "")
                    if digit == "0":
                        await manager.takeover_call(active_call_id)

                elif kind == "stop":
                    if active_call_id:
                        await manager.end_call(active_call_id)
                    break
        except WebSocketDisconnect:
            if active_call_id:
                existing = db.get_call(active_call_id)
                if existing and existing.status == "active_ai":
                    await manager.end_call(active_call_id)

    # --- Plivo XML & Bidirectional Stream WebSocket ---

    @application.api_route("/webhooks/plivo/answer", methods=["GET", "POST"])
    async def plivo_answer(request: Request) -> Response:
        params = dict(request.query_params)
        if request.method == "POST":
            try:
                form = await request.form()
                params.update({k: str(v) for k, v in form.items()})
            except Exception:
                pass
        caller = params.get("From") or "Unknown"
        call_uuid = params.get("CallUUID") or ""
        settings = db.get_settings()
        call, greeting = await manager.start_call(
            caller_number=caller,
            trigger_reason="no_answer",
            provider="plivo",
            external_call_sid=call_uuid,
        )
        ws_base = _resolve_ws_base(request)
        xml = build_plivo_answer_xml(
            wss_stream_url=f"{ws_base}/ws/telephony/plivo?call_id={call.id}",
            opening_greeting=greeting or build_opening_greeting(settings),
            caller_number=caller,
        )
        return Response(content=xml, media_type="application/xml")

    @application.api_route("/webhooks/plivo/transfer", methods=["GET", "POST"])
    async def plivo_transfer(to: str = Query(...)) -> Response:
        return Response(content=build_plivo_transfer_xml(to), media_type="application/xml")

    @application.websocket("/ws/telephony/plivo")
    async def plivo_stream_ws(ws: WebSocket, call_id: Optional[str] = Query(default=None)) -> None:
        await ws.accept()
        active_call_id = call_id
        try:
            while True:
                raw = await ws.receive_text()
                event = json.loads(raw)
                kind = event.get("event")
                if kind == "start" and not active_call_id:
                    start_meta = event.get("start", {})
                    call, _ = await manager.start_call(
                        caller_number=start_meta.get("from", "Unknown"),
                        trigger_reason="no_answer",
                        provider="plivo",
                        external_call_sid=start_meta.get("callId"),
                    )
                    active_call_id = call.id
                elif kind == "media":
                    transcript_hint = event.get("media", {}).get("transcript")
                    if transcript_hint and active_call_id:
                        _, _, should_hangup = await manager.handle_caller_utterance(active_call_id, transcript_hint)
                        if should_hangup:
                            await manager.end_call(active_call_id)
                            break
                elif kind == "stop":
                    if active_call_id:
                        await manager.end_call(active_call_id)
                    break
        except WebSocketDisconnect:
            if active_call_id:
                existing = db.get_call(active_call_id)
                if existing and existing.status == "active_ai":
                    await manager.end_call(active_call_id)

    return application


app = create_app()
