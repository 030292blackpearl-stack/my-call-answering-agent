"""Plivo <Stream> XML Webhook & Bidirectional WebSocket adapter."""

import json
from xml.sax.saxutils import escape
import httpx

from ..config import config


def build_plivo_answer_xml(
    wss_stream_url: str,
    opening_greeting: str,
    caller_number: str = "",
) -> str:
    """
    Generate Plivo Answer URL XML.

    Speaks the immediate unavailability greeting (or hands straight off to bidirectional
    <Stream> WebSocket) so the caller hears a response within milliseconds.
    """
    safe_url = escape(wss_stream_url)
    safe_greeting = escape(opening_greeting)
    safe_caller = escape(caller_number)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'  <Speak voice="Polly.Aditi">{safe_greeting}</Speak>\n'
        f'  <Stream bidirectional="true" keepCallAlive="true" audioTrack="inbound" '
        f'contentType="audio/x-mulaw;rate=8000" extraHeaders="caller={safe_caller}">{safe_url}</Stream>\n'
        "</Response>"
    )


def build_plivo_play_audio_event(stream_id: str, base64_mulaw: str) -> str:
    """Create a Plivo outbound playAudio WebSocket JSON frame."""
    return json.dumps(
        {
            "event": "playAudio",
            "streamId": stream_id,
            "media": {
                "contentType": "audio/x-mulaw",
                "sampleRate": 8000,
                "payload": base64_mulaw,
            },
        }
    )


def build_plivo_clear_audio_event(stream_id: str) -> str:
    """Create a Plivo clearAudio JSON frame on caller interruption."""
    return json.dumps({"event": "clearAudio", "streamId": stream_id})


async def transfer_plivo_call(call_uuid: str, owner_phone: str) -> tuple[bool, str]:
    """Transfer an active Plivo call to the owner's phone via Plivo Call Transfer API."""
    if not (config.plivo_auth_id and config.plivo_auth_token):
        return False, "Plivo credentials not configured; marked call as taken over locally."

    url = f"https://api.plivo.com/v1/Account/{config.plivo_auth_id}/Call/{call_uuid}/"
    transfer_xml_url = f"{config.public_base_url}/webhooks/plivo/transfer?to={owner_phone}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                url,
                auth=(config.plivo_auth_id, config.plivo_auth_token),
                json={"legs": "aleg", "aleg_url": transfer_xml_url, "aleg_method": "POST"},
            )
            if resp.is_success:
                return True, f"Plivo transferring call {call_uuid} to {owner_phone}."
            return False, f"Plivo transfer returned HTTP {resp.status_code}."
    except Exception as exc:
        return False, f"Plivo transfer failed: {exc}"


def build_plivo_transfer_xml(owner_phone: str) -> str:
    """Generate Plivo Dial XML to bridge the caller directly to the owner."""
    safe_phone = escape(owner_phone)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        '  <Speak>Connecting you to the owner now.</Speak>\n'
        f"  <Dial>{safe_phone}</Dial>\n"
        "</Response>"
    )
