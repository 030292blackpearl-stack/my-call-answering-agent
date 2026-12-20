"""Carrier Conditional Call Forwarding (CCF) MMI code generator."""

import re
from urllib.parse import quote

from .models import MMICodeItem, MMIConfigResponse

CARRIERS: dict[str, dict[str, str]] = {
    "jio": {
        "name": "Reliance Jio",
        "note": "Dial each code below from your Jio SIM. Jio routes unanswered calls after the configured ring timeout.",
    },
    "airtel": {
        "name": "Bharti Airtel",
        "note": "Dial each code from your Airtel SIM. Make sure VoLTE/Wi-Fi Calling is active if prompted.",
    },
    "vi": {
        "name": "Vi (Vodafone Idea)",
        "note": "Dial each code from your Vi SIM to activate network-level conditional forwarding.",
    },
    "bsnl": {
        "name": "BSNL",
        "note": "Dial each GSM code from your BSNL SIM.",
    },
    "generic": {
        "name": "Other / Standard GSM Carrier",
        "note": "Standard 3GPP GSM/LTE conditional call forwarding MMI codes.",
    },
}


def sanitize_phone_number(number: str) -> str:
    """Keep leading '+' and digits only so MMI codes dial cleanly."""
    cleaned = re.sub(r"[^\d+]", "", number.strip())
    return cleaned or "+918047000000"


def build_mmi_config(
    carrier_id: str,
    virtual_number: str,
    ring_timeout_seconds: int = 15,
) -> MMIConfigResponse:
    """Generate carrier-specific Conditional Call Forwarding activation & deactivation codes."""
    cid = carrier_id.lower() if carrier_id.lower() in CARRIERS else "generic"
    carrier_meta = CARRIERS[cid]
    num = sanitize_phone_number(virtual_number)

    # Standard 3GPP conditional forwarding MMI codes:
    # *61*<num>**<seconds># -> Forward when unanswered after N seconds
    # *67*<num>#            -> Forward when busy / manually declined ("Ask AI to attend")
    # *62*<num>#            -> Forward when switched off / unreachable
    no_answer_code = f"*61*{num}**{ring_timeout_seconds}#"
    busy_code = f"*67*{num}#"
    unreachable_code = f"*62*{num}#"
    deactivate_code = "##002#"

    items = [
        MMICodeItem(
            condition="When Unanswered (No Reply)",
            description=f"Forwards to your AI assistant if you don't pick up within {ring_timeout_seconds}s.",
            code=no_answer_code,
            tel_uri=f"tel:{quote(no_answer_code)}",
        ),
        MMICodeItem(
            condition="When Declined / Busy (Send to AI)",
            description="Tap Decline when a call rings to immediately send the caller to your AI assistant.",
            code=busy_code,
            tel_uri=f"tel:{quote(busy_code)}",
        ),
        MMICodeItem(
            condition="When Unreachable / Phone Off",
            description="Forwards to your AI assistant when out of network coverage or in Airplane mode.",
            code=unreachable_code,
            tel_uri=f"tel:{quote(unreachable_code)}",
        ),
    ]

    return MMIConfigResponse(
        carrier_id=cid,
        carrier_name=carrier_meta["name"],
        virtual_number=num,
        ring_timeout_seconds=ring_timeout_seconds,
        activate_codes=items,
        activate_all_note=carrier_meta["note"],
        deactivate_all_code=deactivate_code,
        deactivate_all_tel_uri=f"tel:{quote(deactivate_code)}",
        ios_checklist=[
            "Open Settings -> Phone -> Live Voicemail and turn it OFF (prevents iOS from intercepting before carrier forwarding).",
            "Open Settings -> Phone -> Silence Unknown Callers and set it to OFF.",
            "Dial each MMI code above from the iPhone Phone keypad (or tap Activate inside the app).",
            "Before uninstalling the app, always dial ##002# to remove carrier-level forwarding.",
        ],
        android_checklist=[
            "Ensure SIM 1 / SIM 2 matches the number you want screened when dialing the MMI codes.",
            "Keep notifications enabled and set Battery Optimization to Unrestricted for live call takeover alerts.",
            "To send an active ringing call straight to your AI assistant, simply tap Decline / Reject (*67* triggers).",
            "Before uninstalling the app, always dial ##002# to remove carrier-level forwarding.",
        ],
    )
