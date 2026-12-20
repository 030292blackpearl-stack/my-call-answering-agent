"""Pydantic schemas for calls, transcripts, settings, and carrier forwarding."""

from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator

CallStatus = Literal["ringing", "active_ai", "taken_over", "completed", "spam_blocked"]
CallCategory = Literal["Personal", "Delivery", "Work", "Urgent", "Spam", "Unknown"]
TriggerReason = Literal["no_answer", "busy_declined", "unreachable", "manual_delegate", "simulator"]
SpeakerRole = Literal["caller", "assistant", "owner", "system"]
SupportedLanguage = Literal["English", "Hindi", "Hinglish"]


def normalize_language(value: str) -> SupportedLanguage:
    """Normalize user language input to English, Hindi, or Hinglish."""
    cleaned = (value or "").strip().lower()
    if cleaned in {"hindi", "hi", "हिन्दी", "हिंदी"}:
        return "Hindi"
    if cleaned in {"hinglish", "hi-en", "hindi-english"}:
        return "Hinglish"
    return "English"


class AgentSettings(BaseModel):
    """User preferences controlling how the AI answers and screens calls."""

    owner_name: str = Field(default="Padam", min_length=1, max_length=80)
    owner_phone: str = Field(default="+919876543210", min_length=4, max_length=24)
    assistant_name: str = Field(default="Equal AI Assistant", min_length=1, max_length=60)
    callback_eta: str = Field(default="sometime", min_length=1, max_length=60)
    custom_greeting: str = Field(
        default="",
        max_length=400,
        description="Optional override greeting; leaves blank to use standard callback template.",
    )
    language: SupportedLanguage = Field(default="Hinglish")
    auto_detect_language: bool = Field(
        default=True,
        description="Automatically adapt to Hindi/Hinglish/English based on what the caller speaks.",
    )

    @field_validator("language", mode="before")
    @classmethod
    def _validate_language(cls, value: str) -> SupportedLanguage:
        return normalize_language(str(value))
    auto_hangup_spam: bool = Field(default=True)
    spam_categories: list[str] = Field(
        default_factory=lambda: ["Loans", "Credit Cards", "Insurance", "Real Estate", "Telemarketing"]
    )
    quick_replies: list[str] = Field(
        default_factory=lambda: [
            "Tell them I will call back in 15 minutes",
            "Ask them to leave the parcel at the gate",
            "Ask them to send details on WhatsApp",
            "Tell them I am in a meeting right now",
        ]
    )
    carrier: str = Field(default="jio")
    virtual_number: str = Field(default="+918047000000")
    telephony_provider: Literal["exotel", "plivo"] = Field(default="exotel")
    ring_timeout_seconds: int = Field(default=15, ge=5, le=30)
    ai_provider: Literal["auto", "gemini", "openai", "local"] = Field(default="auto")
    gemini_api_key: str = Field(default="")
    openai_api_key: str = Field(default="")


class AgentSettingsUpdate(BaseModel):
    """Partial update payload for AgentSettings."""

    owner_name: Optional[str] = None
    owner_phone: Optional[str] = None
    assistant_name: Optional[str] = None
    callback_eta: Optional[str] = None
    custom_greeting: Optional[str] = None
    language: Optional[SupportedLanguage] = None
    auto_detect_language: Optional[bool] = None

    @field_validator("language", mode="before")
    @classmethod
    def _validate_optional_language(cls, value: Optional[str]) -> Optional[SupportedLanguage]:
        if value is None:
            return None
        return normalize_language(str(value))
    auto_hangup_spam: Optional[bool] = None
    spam_categories: Optional[list[str]] = None
    quick_replies: Optional[list[str]] = None
    carrier: Optional[str] = None
    virtual_number: Optional[str] = None
    telephony_provider: Optional[Literal["exotel", "plivo"]] = None
    ring_timeout_seconds: Optional[int] = Field(default=None, ge=5, le=30)
    ai_provider: Optional[Literal["auto", "gemini", "openai", "local"]] = None
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None


class TranscriptTurn(BaseModel):
    """A single spoken or system turn inside a call."""

    id: int
    call_id: str
    speaker: SpeakerRole
    text: str
    created_at: str


class CallSummaryCard(BaseModel):
    """Equal AI-style 'Green Card' intent and post-call summary."""

    caller_name: str = "Unknown Caller"
    category: CallCategory = "Unknown"
    intent_headline: str = "Awaiting caller intent"
    summary: str = ""
    callback_requested: bool = True
    is_urgent: bool = False
    is_spam: bool = False


class CallRecord(BaseModel):
    """Persisted call session with live metadata, summary card, and turns."""

    id: str
    caller_number: str
    caller_name: str = "Unknown Caller"
    trigger_reason: TriggerReason = "no_answer"
    provider: str = "simulator"
    external_call_sid: Optional[str] = None
    status: CallStatus = "active_ai"
    category: CallCategory = "Unknown"
    caller_purpose: str = ""
    owner_report: str = ""
    intent_headline: str = "Screening incoming call..."
    summary: str = ""
    is_urgent: bool = False
    is_spam: bool = False
    started_at: str
    ended_at: Optional[str] = None
    duration_seconds: int = 0
    turns: list[TranscriptTurn] = Field(default_factory=list)


class QuickReplyRequest(BaseModel):
    """Owner's live instruction or quick reply sent to the AI mid-call."""

    instruction: str = Field(..., min_length=1, max_length=300)


class TakeoverResponse(BaseModel):
    """Response when owner takes over a live AI-handled call."""

    call_id: str
    status: CallStatus
    transfer_initiated: bool
    message: str


class MMICodeItem(BaseModel):
    """Single carrier MMI activation or deactivation code."""

    condition: str
    description: str
    code: str
    tel_uri: str


class MMIConfigResponse(BaseModel):
    """Complete Conditional Call Forwarding setup guide for a carrier."""

    carrier_id: str
    carrier_name: str
    virtual_number: str
    ring_timeout_seconds: int
    activate_codes: list[MMICodeItem]
    activate_all_note: str
    deactivate_all_code: str
    deactivate_all_tel_uri: str
    ios_checklist: list[str]
    android_checklist: list[str]


class SimulateCallCreate(BaseModel):
    """Payload to start a simulated incoming call from the UI or tests."""

    caller_number: str = Field(default="+919811122334")
    caller_name_hint: Optional[str] = None
    trigger_reason: TriggerReason = "no_answer"


class SimulateCallerUtterance(BaseModel):
    """Payload to inject caller speech into an active simulated call."""

    text: str = Field(..., min_length=1, max_length=1000)
