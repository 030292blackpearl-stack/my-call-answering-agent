"""Dynamic multilingual conversational AI engine (English, Hindi, Hinglish)."""

from dataclasses import dataclass
import json
import re
from typing import Optional
import httpx

from .config import config
from .models import AgentSettings, CallCategory, CallRecord, SupportedLanguage

VALID_CATEGORIES: set[str] = {"Personal", "Delivery", "Work", "Urgent", "Spam", "Unknown"}

SPAM_KEYWORDS = (
    "credit card",
    "personal loan",
    "pre-approved loan",
    "instant loan",
    "insurance policy",
    "special offer",
    "real estate",
    "plot for sale",
    "stock tip",
    "crypto",
    "lucky draw",
    "lottery",
    "kyc update",
    "promotional",
    "लोन",
    "क्रेडिट कार्ड",
    "बीमा",
    "ऑफर",
)

DELIVERY_KEYWORDS = (
    "delivery",
    "parcel",
    "package",
    "courier",
    "amazon",
    "flipkart",
    "swiggy",
    "zomato",
    "blinkit",
    "zepto",
    "blue dart",
    "delhivery",
    "gate",
    "otp",
    "पार्सल",
    "डिलीवरी",
    "सामान",
    "गेट",
)

URGENT_KEYWORDS = (
    "urgent",
    "emergency",
    "hospital",
    "accident",
    "police",
    "immediately",
    "critical",
    "right now",
    "asap",
    "zaroori",
    "jaroori",
    "turant",
    "jaldi",
    "इमरजेंसी",
    "अर्जेंट",
    "जरूरी",
    "तुरंत",
)

WORK_KEYWORDS = (
    "meeting",
    "interview",
    "office",
    "client",
    "project",
    "hr ",
    "hr,",
    "deadline",
    "invoice",
    "bank",
    "manager",
    "appointment",
    "ऑफिस",
    "मीटिंग",
    "इंटरव्यू",
    "बैंक",
)

HINGLISH_MARKERS = (
    "haan",
    "nahi",
    "nhi",
    "kya",
    "kaise",
    "kab",
    "kaun",
    "bhai",
    "yaar",
    "sir ji",
    "bol raha",
    "bol rahi",
    "baat karni",
    "kaam tha",
    "zaroori",
    "jaroori",
    "mera naam",
    "main ",
    "hum ",
    "aap",
    "batao",
    "bataiye",
    "bhej",
    "aaya",
    "aayi",
    "chahiye",
    "karna hai",
    "karwana",
    "thoda",
    "abhi",
    "baad mein",
    "sham ko",
    "subah",
    "kal",
    "aaj",
    "theek",
    "thik",
    "shukriya",
    "dhanyawad",
)

GREETING_ONLY_PHRASES = {
    "hi",
    "hello",
    "hey",
    "namaste",
    "namaskar",
    "haan",
    "haanji",
    "yes",
    "hello?",
    "hi?",
    "good morning",
    "good afternoon",
    "good evening",
}

VAGUE_PURPOSE_PHRASES = (
    "just wanted to talk",
    "wanted to talk",
    "need to talk",
    "something personal",
    "kuch kaam tha",
    "ek kaam tha",
    "kaam tha",
    "baat karni thi",
    "baat karni hai",
    "aise hi",
    "normal call",
    "बस बात करनी थी",
    "काम था",
)


@dataclass
class AITurnResult:
    """Structured result from processing a caller turn."""

    reply_text: str
    caller_name: str
    category: CallCategory
    caller_purpose: str
    owner_report: str
    intent_headline: str
    is_urgent: bool
    is_spam: bool
    should_hangup: bool
    summary: str


def build_opening_greeting(settings: AgentSettings) -> str:
    """Construct the initial greeting in English, Hindi, or Hinglish."""
    if settings.custom_greeting.strip():
        return settings.custom_greeting.strip()

    if settings.language == "Hindi":
        return (
            f"नमस्ते, {settings.owner_name} अभी आपका कॉल नहीं उठा पा रहे हैं और {settings.callback_eta} में "
            f"आपको वापस कॉल करेंगे। कृपया बताइए आप कौन बोल रहे हैं और कॉल करने का क्या कारण है?"
        )
    if settings.language == "Hinglish":
        return (
            f"Hi, {settings.owner_name} abhi call attend nahi kar pa rahe hain aur aapko {settings.callback_eta} mein "
            f"call back karenge. Kya aap apna naam aur call karne ka purpose bata sakte hain?"
        )
    return (
        f"Hi, {settings.owner_name} is not able to attend your call right now "
        f"and will call you back in {settings.callback_eta}. "
        f"May I know who is calling and the purpose of your call?"
    )


def detect_turn_language(caller_text: str, settings: AgentSettings) -> SupportedLanguage:
    """Detect whether to reply in Hindi, Hinglish, or English."""
    if not settings.auto_detect_language:
        return settings.language

    if re.search(r"[\u0900-\u097F]", caller_text):
        return "Hindi"

    lowered = f" {caller_text.lower()} "
    if any(f" {marker}" in lowered or f"{marker} " in lowered for marker in HINGLISH_MARKERS):
        return "Hinglish"

    return settings.language


def _extract_caller_name(text: str, current_name: str) -> str:
    """Extract caller name from English, Hindi, or Hinglish introductions."""
    patterns = [
        r"\b(?:my name is|this is|i am|i'm|im|speaking)\s+([A-Za-z]{2,25}(?:\s+[A-Za-z]{2,25})?)",
        r"\b(?:hi|hello|hey),?\s+(?:it's|its|this is|i am|i'm)\s+([A-Za-z]{2,25}(?:\s+[A-Za-z]{2,25})?)",
        r"\b(?:mera naam|main|mein)\s+([A-Za-z]{2,25})\s+(?:hai|bol raha|bol rahi|hu|hoon)",
        r"(?:मेरा नाम|मैं)\s+([^\s,।]{2,20})\s+(?:हूँ|बोल रहा|बोल रही)",
    ]
    blocked_words = {
        "calling",
        "here",
        "from",
        "speaking",
        "urgent",
        "delivery",
        "sorry",
        "not",
        "at",
        "with",
        "regarding",
        "about",
        "sir",
        "madam",
        "to",
        "and",
        "ek",
        "kuch",
    }
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            words = [w for w in match.group(1).strip().split() if w]
            if not words or words[0].lower() in blocked_words:
                continue
            if len(words) > 1 and words[1].lower() in blocked_words:
                words = words[:1]
            candidate = " ".join(w if re.search(r"[\u0900-\u097F]", w) else w.capitalize() for w in words)
            if len(candidate) >= 2:
                return candidate
    return current_name


def _extract_specific_purpose(text: str, existing_purpose: str) -> str:
    """Extract clean purpose text if the caller actually gave a reason for calling."""
    stripped = text.strip()
    lowered = re.sub(r"[^\w\s\u0900-\u097F]", "", stripped.lower()).strip()

    if not lowered or lowered in GREETING_ONLY_PHRASES:
        return existing_purpose

    if any(vague in lowered for vague in VAGUE_PURPOSE_PHRASES) and len(lowered.split()) <= 6:
        return existing_purpose

    # Strip pure intro prefix like "Hi I am Ramesh, " to isolate the actual purpose clause
    cleaned = re.sub(
        r"^(?:hi|hello|hey|namaste)[,!\s]*(?:my name is|this is|i am|i'm|mera naam|main)\s+[A-Za-z\u0900-\u097F]+(?:\s+(?:bol raha|bol rahi|hoon|hu|hai))?[,.\s-]*",
        "",
        stripped,
        flags=re.IGNORECASE,
    ).strip()

    # If the caller literally ONLY gave their name ("I am Rahul"), don't treat name as purpose
    if not cleaned or len(cleaned.split()) <= 2 and _extract_caller_name(stripped, "Unknown Caller") != "Unknown Caller":
        return existing_purpose

    if len(cleaned) >= 6:
        if existing_purpose and cleaned.lower() not in existing_purpose.lower():
            return f"{existing_purpose}; {cleaned}"
        return cleaned
    return existing_purpose


def _classify_local(text: str, settings: AgentSettings) -> tuple[CallCategory, bool, bool]:
    lowered = text.lower()
    is_urgent = any(kw in lowered for kw in URGENT_KEYWORDS)
    is_spam = any(kw in lowered for kw in SPAM_KEYWORDS)

    for cat in settings.spam_categories:
        cat_l = cat.strip().lower()
        if cat_l and cat_l in lowered:
            is_spam = True

    if is_spam and not is_urgent:
        return "Spam", False, True
    if any(kw in lowered for kw in DELIVERY_KEYWORDS):
        return "Delivery", is_urgent, False
    if is_urgent:
        return "Urgent", True, False
    if any(kw in lowered for kw in WORK_KEYWORDS):
        return "Work", False, False
    if any(w in lowered for w in ("friend", "brother", "sister", "mom", "dad", "home", "family", "dinner", "party", "dost", "ghar", "परिवार", "दोस्त")):
        return "Personal", False, False
    return "Unknown", is_urgent, is_spam


def _format_owner_report(caller_name: str, purpose: str, owner_name: str, is_spam: bool) -> str:
    """Create the direct report shown to the owner explaining what the caller told the AI."""
    if is_spam:
        return f"Blocked/flagged spam from {caller_name}. Caller pitch: {purpose or 'Promotional call'}"
    if purpose:
        return f"{caller_name} told me they called regarding: {purpose}"
    return f"{caller_name} called {owner_name}, waiting for specific purpose."


def _localized_reply(
    *,
    lang: SupportedLanguage,
    kind: str,
    owner_name: str,
    callback_eta: str,
    caller_name: str,
    purpose: str,
    pending_instruction: Optional[str] = None,
) -> str:
    name_en = caller_name if caller_name != "Unknown Caller" else "there"
    name_hi = caller_name if caller_name != "Unknown Caller" else "जी"

    if kind == "instruction" and pending_instruction:
        if lang == "Hindi":
            return f"{owner_name} ने अभी संदेश भेजा है: {pending_instruction}। क्या कुछ और बताना है?"
        if lang == "Hinglish":
            return f"{owner_name} ne abhi message diya hai: {pending_instruction}. Kya aapko kuch aur add karna hai?"
        return f"{owner_name} asked me to let you know: {pending_instruction}. Is there anything else you'd like me to share?"

    if kind == "spam":
        if lang == "Hindi":
            return f"कॉल करने के लिए धन्यवाद, लेकिन {owner_name} को अभी किसी प्रमोशनल या लोन/कार्ड ऑफर की आवश्यकता नहीं है। नमस्ते।"
        if lang == "Hinglish":
            return f"Call karne ke liye thanks, par {owner_name} abhi kisi promotional ya sales call mein interested nahi hain. Have a good day!"
        return f"Thank you for calling, however {owner_name} is not interested in promotional or sales offers right now. Goodbye."

    if kind == "ask_purpose":
        if lang == "Hindi":
            return f"धन्यवाद {name_hi}, कृपया बताएं कि आप किस विशेष विषय या काम के बारे में कॉल कर रहे हैं ताकि मैं {owner_name} को सही जानकारी दे सकूँ?"
        if lang == "Hinglish":
            return f"Thanks {name_en}, aap kis specific kaam ya topic ke liye call kar rahe hain? Bata dijiye taaki main {owner_name} ko exact purpose bata sakoon."
        return f"Thanks {name_en}. Could you share the specific purpose of your call so I can inform {owner_name} before they call you back?"

    if kind == "clarify_vague":
        if lang == "Hindi":
            return f"जी ठीक है, थोड़ा विस्तार से बता सकते हैं कि किस बात के लिए कॉल किया है? ताकि {owner_name} को मैं पूरा संदर्भ बता सकूँ।"
        if lang == "Hinglish":
            return f"Samajh gaya, par kya aap thoda specific detail de sakte hain ki baat kis baare mein hai? Taaki {owner_name} ko exact reason pata rahe."
        return f"Got it—could you share a brief detail on what it's about, so {owner_name} knows the exact context when calling back?"

    if kind == "ask_name_with_purpose":
        if lang == "Hindi":
            return f"समझ गया, मैं {owner_name} को बता दूँगा कि आपने '{purpose}' के बारे में कॉल किया था। वे {callback_eta} में वापस कॉल करेंगे। क्या मैं आपका शुभ नाम जान सकता हूँ?"
        if lang == "Hinglish":
            return f"Got it, main {owner_name} ko bata dunga ki aapne '{purpose}' ke liye call kiya tha. Woh {callback_eta} mein call back karenge. Aapka naam kya bata doon?"
        return f"Understood, I'll let {owner_name} know you called about '{purpose}', and they'll call you back in {callback_eta}. May I also have your name?"

    if kind == "delivery":
        if lang == "Hindi":
            return f"डिलीवरी की जानकारी के लिए धन्यवाद! {owner_name} अभी कॉल नहीं ले पा रहे हैं और {callback_eta} में कॉल करेंगे। क्या पार्सल गेट/सिक्योरिटी पर रखा जा सकता है?"
        if lang == "Hinglish":
            return f"Delivery update ke liye thanks! {owner_name} abhi call attend nahi kar pa rahe aur {callback_eta} mein call back karenge. Kya parcel gate ya security par rakh sakte hain?"
        return f"Thanks for the delivery update! {owner_name} is unable to take the call right now and will call you back in {callback_eta}. Can it wait or be left at the gate/security?"

    if kind == "urgent":
        if lang == "Hindi":
            return f"मैं समझ गया यह बहुत जरूरी है। मैंने {owner_name} को तुरंत अलर्ट भेज दिया है कि आपने '{purpose}' के लिए कॉल किया है। कृपया कोई और जरूरी विवरण हो तो बताएं।"
        if lang == "Hinglish":
            return f"Samajh gaya yeh urgent hai! Main {owner_name} ko turant alert bhej raha hoon ki aapne '{purpose}' ke liye call kiya hai. Koi aur detail deni ho toh bataiye."
        return f"Understood—I am flagging this as urgent and notifying {owner_name} immediately that you called about '{purpose}'. Please share any extra detail if needed."

    if kind == "goodbye":
        if lang == "Hindi":
            return f"धन्यवाद {name_hi}। मैंने {owner_name} को बता दिया है कि आपने '{purpose or 'कॉल बैक'}' के लिए कॉल किया था। वे {callback_eta} में वापस कॉल करेंगे। नमस्ते!"
        if lang == "Hinglish":
            return f"Thanks {name_en}! Maine {owner_name} ko inform kar diya hai ki aapne '{purpose or 'baat karne'}' ke liye call kiya tha. Woh {callback_eta} mein call back karenge. Bye!"
        return f"Thank you, {name_en}. I've informed {owner_name} that you called regarding '{purpose or 'your message'}', and they will call you back in {callback_eta}. Goodbye!"

    # Default confirm specific purpose dynamically
    if lang == "Hindi":
        return f"धन्यवाद {name_hi}, मैंने नोट कर लिया है कि आपने '{purpose}' के लिए कॉल किया है। मैं {owner_name} को यह बता दूँगा और वे {callback_eta} में वापस कॉल करेंगे। क्या कुछ और बताना है?"
    if lang == "Hinglish":
        return f"Thanks {name_en}, maine note kar liya hai ki aapne '{purpose}' ke liye call kiya hai. Main {owner_name} ko yeh bata dunga aur woh {callback_eta} mein call back karenge. Kuch aur add karna hai?"
    return f"Thank you, {name_en}. I've noted that you're calling regarding '{purpose}' and will let {owner_name} know. They will call you back in {callback_eta}. Anything else to add?"


def _local_fallback_turn(
    call: CallRecord,
    caller_text: str,
    settings: AgentSettings,
    pending_instruction: Optional[str] = None,
) -> AITurnResult:
    """Dynamic multilingual rule-based screener when external LLM keys aren't set."""
    lang = detect_turn_language(caller_text, settings)
    caller_name = _extract_caller_name(caller_text, call.caller_name)
    caller_purpose = _extract_specific_purpose(caller_text, call.caller_purpose)
    category, is_urgent, is_spam = _classify_local(caller_text, settings)
    if call.category != "Unknown" and category == "Unknown":
        category = call.category
    is_urgent = is_urgent or call.is_urgent
    is_spam = is_spam or call.is_spam

    lowered = caller_text.lower()
    caller_turns_count = sum(1 for t in call.turns if t.speaker == "caller") + 1
    vague_hit = any(v in lowered for v in VAGUE_PURPOSE_PHRASES)

    if pending_instruction:
        reply = _localized_reply(
            lang=lang,
            kind="instruction",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
            pending_instruction=pending_instruction,
        )
        should_hangup = False
    elif is_spam and settings.auto_hangup_spam:
        reply = _localized_reply(
            lang=lang,
            kind="spam",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = True
    elif any(bye in lowered for bye in ("bye", "thank you", "thanks", "okay", "alright", "that's all", "nothing else", "shukriya", "dhanyawad", "bas itna hi", "ठीक है", "धन्यवाद")) and caller_turns_count >= 2 and caller_purpose:
        reply = _localized_reply(
            lang=lang,
            kind="goodbye",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = True
    elif not caller_purpose and vague_hit:
        reply = _localized_reply(
            lang=lang,
            kind="clarify_vague",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = False
    elif not caller_purpose:
        reply = _localized_reply(
            lang=lang,
            kind="ask_purpose",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = False
    elif is_urgent:
        reply = _localized_reply(
            lang=lang,
            kind="urgent",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = False
    elif category == "Delivery":
        reply = _localized_reply(
            lang=lang,
            kind="delivery",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = caller_turns_count >= 4
    elif caller_name == "Unknown Caller" and caller_turns_count <= 2:
        reply = _localized_reply(
            lang=lang,
            kind="ask_name_with_purpose",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = False
    else:
        reply = _localized_reply(
            lang=lang,
            kind="confirm_purpose",
            owner_name=settings.owner_name,
            callback_eta=settings.callback_eta,
            caller_name=caller_name,
            purpose=caller_purpose,
        )
        should_hangup = caller_turns_count >= 4

    owner_report = _format_owner_report(caller_name, caller_purpose, settings.owner_name, is_spam)
    intent_headline = owner_report if caller_purpose else f"{caller_name}: Asking for purpose of call"
    summary = build_summary_text(
        caller_name=caller_name,
        category=category,
        caller_purpose=caller_purpose,
        caller_utterances=[t.text for t in call.turns if t.speaker == "caller"] + [caller_text],
        owner_name=settings.owner_name,
        callback_eta=settings.callback_eta,
        is_urgent=is_urgent,
        is_spam=is_spam,
    )

    return AITurnResult(
        reply_text=reply,
        caller_name=caller_name,
        category=category,
        caller_purpose=caller_purpose,
        owner_report=owner_report,
        intent_headline=intent_headline,
        is_urgent=is_urgent,
        is_spam=is_spam,
        should_hangup=should_hangup,
        summary=summary,
    )


def build_summary_text(
    *,
    caller_name: str,
    category: CallCategory,
    caller_purpose: str = "",
    caller_utterances: list[str],
    owner_name: str,
    callback_eta: str,
    is_urgent: bool,
    is_spam: bool,
) -> str:
    """Create a concise Equal AI-style summary card telling the owner what the caller said."""
    combined = " | ".join(u.strip() for u in caller_utterances if u.strip())
    if not combined:
        return f"Call answered by AI on behalf of {owner_name}. Caller disconnected before stating purpose."
    if is_spam:
        return f"Identified as {category} / promotional call from {caller_name}. Caller said: \"{combined[:180]}\""
    urgency_tag = " [URGENT]" if is_urgent else ""
    purpose_text = caller_purpose or combined[:220]
    return (
        f"{caller_name} ({category}{urgency_tag}) told the AI: \"{purpose_text}\". "
        f"AI informed caller that {owner_name} will call back in {callback_eta}."
    )


def _system_prompt(settings: AgentSettings, call: CallRecord, pending_instruction: Optional[str]) -> str:
    instr_block = (
        f"\nCRITICAL OWNER LIVE INSTRUCTION (relay this naturally right now): {pending_instruction}"
        if pending_instruction
        else ""
    )
    auto_lang_rule = (
        "Match the caller's language dynamically across English, Hindi (Devanagari), or Hinglish (natural conversational Hindi in Latin script)."
        if settings.auto_detect_language
        else f"Always speak strictly in {settings.language}."
    )
    return (
        f"You are {settings.assistant_name}, a dynamic, natural-sounding AI personal phone secretary answering on behalf of {settings.owner_name}. "
        f"Core rules:\n"
        f"1. {settings.owner_name} is unable to attend the call right now and will call back in {settings.callback_eta}.\n"
        f"2. Preferred language: {settings.language}. {auto_lang_rule}\n"
        f"3. Speak dynamically and naturally like a real human secretary (1-2 crisp phone-friendly sentences; never repeat identical canned phrases).\n"
        f"4. Your primary goal is to ask who is calling and the SPECIFIC PURPOSE of calling. If the caller is vague, politely ask a follow-up question to get the exact reason.\n"
        f"5. Once the caller states their specific purpose, briefly confirm what you understood so they know {settings.owner_name} will receive the exact message.\n"
        f"6. Detect spam categories ({', '.join(settings.spam_categories)}). Auto-hangup spam: {settings.auto_hangup_spam}.{instr_block}\n"
        f"Respond ONLY with valid JSON containing keys: "
        f"reply_text (string), caller_name (string, keep '{call.caller_name}' if unknown), "
        f"category (Personal|Delivery|Work|Urgent|Spam|Unknown), "
        f"caller_purpose (exact specific purpose stated by caller, or empty string if not yet stated), "
        f"owner_report (concise direct report to {settings.owner_name}, e.g. 'Ramesh told me they called regarding: ...'), "
        f"intent_headline (short 5-10 word Green Card headline), "
        f"is_urgent (boolean), is_spam (boolean), should_hangup (boolean), summary (1-2 sentence summary)."
    )


def _parse_llm_json(raw: str, fallback: AITurnResult, owner_name: str) -> AITurnResult:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    data = json.loads(cleaned)
    category = data.get("category", fallback.category)
    if category not in VALID_CATEGORIES:
        category = fallback.category
    caller_name = str(data.get("caller_name") or fallback.caller_name)
    caller_purpose = str(data.get("caller_purpose") or fallback.caller_purpose)
    is_spam = bool(data.get("is_spam", fallback.is_spam))
    owner_report = str(
        data.get("owner_report")
        or _format_owner_report(caller_name, caller_purpose, owner_name, is_spam)
    )
    return AITurnResult(
        reply_text=str(data.get("reply_text") or fallback.reply_text),
        caller_name=caller_name,
        category=category,  # type: ignore[arg-type]
        caller_purpose=caller_purpose,
        owner_report=owner_report,
        intent_headline=str(data.get("intent_headline") or fallback.intent_headline),
        is_urgent=bool(data.get("is_urgent", fallback.is_urgent)),
        is_spam=is_spam,
        should_hangup=bool(data.get("should_hangup", fallback.should_hangup)),
        summary=str(data.get("summary") or fallback.summary),
    )


def resolve_provider_and_key(settings: AgentSettings) -> tuple[str, str]:
    """Resolve active AI provider and API key from user settings or env config."""
    gemini_key = (settings.gemini_api_key or config.gemini_api_key).strip()
    openai_key = (settings.openai_api_key or config.openai_api_key).strip()
    pref = (settings.ai_provider or config.ai_provider or "auto").lower()

    if pref == "local":
        return "local", ""
    if pref == "gemini":
        return ("gemini", gemini_key) if gemini_key else ("local", "")
    if pref == "openai":
        return ("openai", openai_key) if openai_key else ("local", "")
    if gemini_key:
        return "gemini", gemini_key
    if openai_key:
        return "openai", openai_key
    return "local", ""


async def generate_ai_turn(
    call: CallRecord,
    caller_text: str,
    settings: AgentSettings,
    pending_instruction: Optional[str] = None,
) -> AITurnResult:
    """Process a caller utterance through Gemini, OpenAI, or the local dynamic fallback."""
    fallback = _local_fallback_turn(call, caller_text, settings, pending_instruction)
    provider, api_key = resolve_provider_and_key(settings)
    if provider == "local":
        return fallback

    history_lines = [f"{t.speaker.upper()}: {t.text}" for t in call.turns[-10:]]
    history_lines.append(f"CALLER: {caller_text}")
    user_prompt = "Conversation so far:\n" + "\n".join(history_lines)
    sys_prompt = _system_prompt(settings, call, pending_instruction)

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            if provider == "gemini":
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{config.gemini_model}:generateContent?key={api_key}"
                )
                payload = {
                    "systemInstruction": {"parts": [{"text": sys_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
                }
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                return _parse_llm_json(raw_text, fallback, settings.owner_name)

            if provider == "openai":
                url = "https://api.openai.com/v1/chat/completions"
                payload = {
                    "model": config.openai_model,
                    "response_format": {"type": "json_object"},
                    "temperature": 0.4,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                headers = {"Authorization": f"Bearer {api_key}"}
                resp = await client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                raw_text = resp.json()["choices"][0]["message"]["content"]
                return _parse_llm_json(raw_text, fallback, settings.owner_name)
    except Exception:
        return fallback

    return fallback


async def test_ai_connection(settings: AgentSettings) -> dict[str, str | bool]:
    """Verify configured Gemini or OpenAI API key with a minimal request."""
    provider, api_key = resolve_provider_and_key(settings)
    if provider == "local":
        return {
            "ok": True,
            "provider": "local",
            "message": "Using built-in offline dynamic engine (no API key entered).",
        }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            if provider == "gemini":
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{config.gemini_model}:generateContent?key={api_key}"
                )
                resp = await client.post(
                    url,
                    json={"contents": [{"role": "user", "parts": [{"text": "Reply with OK"}]}]},
                )
                resp.raise_for_status()
                return {"ok": True, "provider": "gemini", "message": "Gemini API key verified successfully."}
            if provider == "openai":
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"model": config.openai_model, "messages": [{"role": "user", "content": "Reply OK"}], "max_tokens": 5},
                )
                resp.raise_for_status()
                return {"ok": True, "provider": "openai", "message": "OpenAI API key verified successfully."}
    except Exception as exc:
        return {"ok": False, "provider": provider, "message": f"{provider} key check failed: {exc}"}
    return {"ok": False, "provider": provider, "message": "Unknown provider"}
