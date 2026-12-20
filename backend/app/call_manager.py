"""Real-time call orchestration and WebSocket broadcast hub."""

import asyncio
from typing import Any, Optional
from fastapi import WebSocket

from .ai_engine import build_opening_greeting, build_summary_text, generate_ai_turn
from .database import Database
from .models import CallRecord, TriggerReason
from .telephony.exotel import transfer_exotel_call
from .telephony.plivo import transfer_plivo_call


class CallManager:
    """Coordinates active call sessions, AI turns, quick replies, takeover, and live UI updates."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._dashboard_clients: set[WebSocket] = set()
        self._pending_instructions: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def register_dashboard(self, ws: WebSocket) -> None:
        """Accept and track a live mobile/web dashboard WebSocket client."""
        await ws.accept()
        async with self._lock:
            self._dashboard_clients.add(ws)

    async def unregister_dashboard(self, ws: WebSocket) -> None:
        """Remove a disconnected dashboard WebSocket client."""
        async with self._lock:
            self._dashboard_clients.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        """Broadcast a real-time event to all connected mobile/web consoles."""
        message = {"type": event_type, "payload": payload}
        async with self._lock:
            clients = list(self._dashboard_clients)
        dead: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._dashboard_clients.discard(ws)

    async def start_call(
        self,
        *,
        caller_number: str,
        trigger_reason: TriggerReason = "no_answer",
        provider: str = "simulator",
        external_call_sid: Optional[str] = None,
        caller_name: str = "Unknown Caller",
    ) -> tuple[CallRecord, str]:
        """Start an AI-answered call session and immediately speak the unavailability greeting."""
        settings = self.db.get_settings()
        call = self.db.create_call(
            caller_number=caller_number,
            trigger_reason=trigger_reason,
            provider=provider,
            external_call_sid=external_call_sid,
            caller_name=caller_name,
        )
        greeting = build_opening_greeting(settings)
        self.db.add_turn(call.id, "assistant", greeting)
        updated = self.db.update_call(
            call.id,
            intent_headline=f"Answered ({trigger_reason.replace('_', ' ')}) - waiting for caller",
            summary=f"AI answered call for {settings.owner_name} and stated callback in {settings.callback_eta}.",
        )
        assert updated is not None
        await self.broadcast("call_started", updated.model_dump())
        return updated, greeting

    async def handle_caller_utterance(self, call_id: str, caller_text: str) -> tuple[CallRecord, str, bool]:
        """Process caller speech, generate AI response, update Green Card summary, and broadcast."""
        call = self.db.get_call(call_id)
        if not call:
            raise KeyError(f"Call {call_id} not found")

        self.db.add_turn(call_id, "caller", caller_text)
        if call.status == "taken_over":
            # Owner already took over; log caller utterance without AI speaking over owner.
            refreshed = self.db.get_call(call_id)
            assert refreshed is not None
            await self.broadcast("call_updated", refreshed.model_dump())
            return refreshed, "", False

        settings = self.db.get_settings()
        pending_instruction = self._pending_instructions.pop(call_id, None)
        refreshed_for_ai = self.db.get_call(call_id)
        assert refreshed_for_ai is not None

        ai_result = await generate_ai_turn(
            refreshed_for_ai,
            caller_text,
            settings,
            pending_instruction=pending_instruction,
        )
        self.db.add_turn(call_id, "assistant", ai_result.reply_text)

        new_status = call.status
        ended = False
        if ai_result.should_hangup:
            new_status = "spam_blocked" if ai_result.is_spam else "completed"
            ended = True

        updated = self.db.update_call(
            call_id,
            status=new_status,
            caller_name=ai_result.caller_name,
            category=ai_result.category,
            caller_purpose=ai_result.caller_purpose,
            owner_report=ai_result.owner_report,
            intent_headline=ai_result.intent_headline,
            summary=ai_result.summary,
            is_urgent=ai_result.is_urgent,
            is_spam=ai_result.is_spam,
            ended=ended,
        )
        assert updated is not None
        await self.broadcast("call_updated", updated.model_dump())
        return updated, ai_result.reply_text, ai_result.should_hangup

    async def send_quick_reply(self, call_id: str, instruction: str) -> tuple[CallRecord, str]:
        """Inject an owner quick reply or prompt mid-call and speak it immediately."""
        call = self.db.get_call(call_id)
        if not call:
            raise KeyError(f"Call {call_id} not found")
        settings = self.db.get_settings()

        # Record owner's instruction as system cue and speak a natural relay immediately.
        self.db.add_turn(call_id, "system", f"Owner instruction: {instruction}")
        spoken_reply = f"{settings.owner_name} sent a quick note: {instruction}."
        self.db.add_turn(call_id, "assistant", spoken_reply)
        self._pending_instructions[call_id] = instruction

        updated = self.db.get_call(call_id)
        assert updated is not None
        await self.broadcast("call_updated", updated.model_dump())
        return updated, spoken_reply

    async def takeover_call(self, call_id: str) -> tuple[CallRecord, bool, str]:
        """One-tap takeover: hand active call from AI back to the owner."""
        call = self.db.get_call(call_id)
        if not call:
            raise KeyError(f"Call {call_id} not found")
        settings = self.db.get_settings()

        transfer_ok = False
        detail = f"{settings.owner_name} took over the call."
        if call.provider == "exotel" and call.external_call_sid:
            transfer_ok, detail = await transfer_exotel_call(call.external_call_sid, settings.owner_phone)
        elif call.provider == "plivo" and call.external_call_sid:
            transfer_ok, detail = await transfer_plivo_call(call.external_call_sid, settings.owner_phone)

        self.db.add_turn(call_id, "system", f"One-tap takeover by {settings.owner_name}. {detail}")
        updated = self.db.update_call(call_id, status="taken_over")
        assert updated is not None
        await self.broadcast("call_updated", updated.model_dump())
        return updated, transfer_ok, detail

    async def owner_speak(self, call_id: str, text: str) -> CallRecord:
        """Record what the owner says after taking over a call (used in simulator/live view)."""
        call = self.db.get_call(call_id)
        if not call:
            raise KeyError(f"Call {call_id} not found")
        self.db.add_turn(call_id, "owner", text)
        updated = self.db.get_call(call_id)
        assert updated is not None
        await self.broadcast("call_updated", updated.model_dump())
        return updated

    async def end_call(self, call_id: str) -> CallRecord:
        """End an active call and finalize its Equal AI summary card."""
        call = self.db.get_call(call_id)
        if not call:
            raise KeyError(f"Call {call_id} not found")
        settings = self.db.get_settings()
        caller_utterances = [t.text for t in call.turns if t.speaker == "caller"]
        final_summary = call.summary or build_summary_text(
            caller_name=call.caller_name,
            category=call.category,
            caller_purpose=call.caller_purpose,
            caller_utterances=caller_utterances,
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            is_urgent=call.is_urgent,
            is_spam=call.is_spam,
        )
        final_status = "spam_blocked" if call.is_spam else "completed"
        self.db.add_turn(call_id, "system", "Call ended.")
        updated = self.db.update_call(
            call_id,
            status=final_status,
            summary=final_summary,
            ended=True,
        )
        assert updated is not None
        self._pending_instructions.pop(call_id, None)
        await self.broadcast("call_ended", updated.model_dump())
        return updated
