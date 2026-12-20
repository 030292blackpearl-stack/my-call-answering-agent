"""Exotel Voicebot Applet (AgentStream) WebSocket & Call Control adapter."""

import base64
import json
from typing import Any, Optional
import httpx

from ..config import config

EXOTEL_CHUNK_ALIGNMENT = 320
EXOTEL_MIN_CHUNK_BYTES = 3200


def normalize_exotel_pcm_chunks(raw_pcm_bytes: bytes, chunk_size: int = 3200) -> list[str]:
    """
    Split 8kHz 16-bit mono PCM audio into Exotel-compliant base64 chunks.

    Exotel requires outbound audio payloads to be multiples of 320 bytes
    (minimum 3.2 KB, maximum 100 KB).
    """
    if not raw_pcm_bytes:
        return []
    aligned_size = max(EXOTEL_MIN_CHUNK_BYTES, (chunk_size // EXOTEL_CHUNK_ALIGNMENT) * EXOTEL_CHUNK_ALIGNMENT)
    chunks: list[str] = []
    for offset in range(0, len(raw_pcm_bytes), aligned_size):
        piece = raw_pcm_bytes[offset : offset + aligned_size]
        remainder = len(piece) % EXOTEL_CHUNK_ALIGNMENT
        if remainder != 0:
            piece += b"\x00" * (EXOTEL_CHUNK_ALIGNMENT - remainder)
        if len(piece) < EXOTEL_MIN_CHUNK_BYTES:
            piece += b"\x00" * (EXOTEL_MIN_CHUNK_BYTES - len(piece))
        chunks.append(base64.b64encode(piece).decode("ascii"))
    return chunks


def build_exotel_media_event(stream_sid: str, base64_payload: str) -> str:
    """Create an Exotel outbound media JSON frame."""
    return json.dumps(
        {
            "event": "media",
            "stream_sid": stream_sid,
            "media": {"payload": base64_payload},
        }
    )


def build_exotel_clear_event(stream_sid: str) -> str:
    """Create an Exotel outbound clear JSON frame for caller barge-in interruption."""
    return json.dumps({"event": "clear", "stream_sid": stream_sid})


def build_exotel_mark_event(stream_sid: str, name: str) -> str:
    """Create an Exotel outbound mark JSON frame to track playback completion."""
    return json.dumps({"event": "mark", "stream_sid": stream_sid, "mark": {"name": name}})


def build_exotel_voicebot_response(wss_url: str, custom_params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Build dynamic HTTP JSON response if Exotel Passthru/Voicebot fetches stream target."""
    return {
        "stream_url": wss_url,
        "sample_rate": 8000,
        "custom_parameters": custom_params or {},
    }


async def transfer_exotel_call(call_sid: str, owner_phone: str) -> tuple[bool, str]:
    """
    Initiate a call transfer/connect to the owner's phone via Exotel REST API.

    Returns (initiated, detail_message). When Exotel credentials are not configured,
    returns (False, reason) cleanly so the app can prompt local/tel: fallback.
    """
    if not (config.exotel_account_sid and config.exotel_api_key and config.exotel_api_token):
        return False, "Exotel API credentials not configured; marked call as taken over locally."

    url = (
        f"https://{config.exotel_api_key}:{config.exotel_api_token}@"
        f"{config.exotel_subdomain}/v1/Accounts/{config.exotel_account_sid}/Calls/connect.json"
    )
    payload = {
        "From": config.exotel_virtual_number,
        "To": owner_phone,
        "CallerId": config.exotel_virtual_number,
        "CustomField": f"takeover:{call_sid}",
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, data=payload)
            if resp.is_success:
                return True, f"Exotel bridging call {call_sid} to {owner_phone}."
            return False, f"Exotel transfer returned HTTP {resp.status_code}."
    except Exception as exc:
        return False, f"Exotel transfer failed: {exc}"
