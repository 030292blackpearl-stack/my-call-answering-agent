"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class AppConfig:
    """Runtime settings for server, AI providers, and telephony adapters."""

    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    db_path: str = os.getenv("DB_PATH", str(BASE_DIR / "call_agent.db"))

    ai_provider: str = os.getenv("AI_PROVIDER", "auto").lower()
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

    telephony_provider: str = os.getenv("TELEPHONY_PROVIDER", "exotel").lower()
    exotel_account_sid: str = os.getenv("EXOTEL_ACCOUNT_SID", "").strip()
    exotel_api_key: str = os.getenv("EXOTEL_API_KEY", "").strip()
    exotel_api_token: str = os.getenv("EXOTEL_API_TOKEN", "").strip()
    exotel_subdomain: str = os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com").strip()
    exotel_virtual_number: str = os.getenv("EXOTEL_VIRTUAL_NUMBER", "+918047000000").strip()

    plivo_auth_id: str = os.getenv("PLIVO_AUTH_ID", "").strip()
    plivo_auth_token: str = os.getenv("PLIVO_AUTH_TOKEN", "").strip()
    plivo_virtual_number: str = os.getenv("PLIVO_VIRTUAL_NUMBER", "+918047000000").strip()

    def resolved_ai_provider(self) -> str:
        """Return active AI provider after resolving 'auto'."""
        if self.ai_provider in {"gemini", "openai", "local"}:
            if self.ai_provider == "gemini" and not self.gemini_api_key:
                return "local"
            if self.ai_provider == "openai" and not self.openai_api_key:
                return "local"
            return self.ai_provider
        if self.gemini_api_key:
            return "gemini"
        if self.openai_api_key:
            return "openai"
        return "local"

    def active_virtual_number(self) -> str:
        """Return configured virtual DID number for the active telephony provider."""
        if self.telephony_provider == "plivo":
            return self.plivo_virtual_number
        return self.exotel_virtual_number


config = AppConfig()
