# Reverse Engineering `myequal.ai` (Equal AI) — Architecture & Technical Blueprint

This document details how **Equal AI (`myequal.ai`)** works end-to-end across cellular networks, cloud telephony, real-time conversational AI, and mobile OS constraints, and maps each component to our clean-room implementation in this repository.

---

## 1. Core Mechanism: Carrier-Level Conditional Call Forwarding (CCF)

Equal AI does **not** intercept GSM/LTE/5G voice calls locally inside the Android/iOS dialer (iOS forbids third-party call audio interception, and modern Android restricts `CAPTURE_AUDIO_OUTPUT` to system apps). Instead, it uses **Carrier-Level Conditional Call Forwarding (CCF)** via standard 3GPP **MMI (Man-Machine Interface) codes**:

| Condition | Trigger | Standard GSM MMI Code | Deactivate Code |
| :--- | :--- | :--- | :--- |
| **No Reply** | Phone rings out without pickup (user unable to attend) | `*61*<VirtualNumber>#` | `##61#` |
| **Busy / Declined** | User taps Decline / Send to Assistant | `*67*<VirtualNumber>#` | `##67#` |
| **Unreachable** | Phone off, Airplane mode, or no signal | `*62*<VirtualNumber>#` | `##62#` |
| **Clear All** | Disable all forwarding (must run before uninstalling!) | — | `##002#` |

### India Telecom Carrier Specifics (Jio, Airtel, Vi, BSNL)
* **Jio / Airtel / Vi / BSNL** support standard GSM CCF codes, though some carriers allow specifying ring delay before `*61*` forwarding (e.g., `*61*<Number>**15#` for 15 seconds).
* **Important iOS Caveat:** On iOS 17+, Apple's **Live Voicemail** and **Silence Unknown Callers** intercept calls *on-device* before carrier CCF triggers. Users must disable both in iOS Settings for network forwarding to reach the virtual number.
* **The Uninstall Trap:** Because CCF rules live in the **telecom carrier's HLR/IMS switchboard**, deleting the app does *not* stop forwarding. The app must provide a prominent **`##002#` Deactivate All Forwarding** action.

---

## 2. End-to-End Call Interception & AI Pipeline

```
Caller dials User's Mobile (+91-XXXXXXXXXX)
   │
   ├── User doesn't pick up (*61*) OR User declines/delegates (*67*) OR Unreachable (*62*)
   ▼
Carrier Diverts Call (with Diversion / Original-Called-Number header)
   ▼
Cloud Telephony DID Number (Exotel / Plivo)
   │
   ├── Inbound Webhook (/webhooks/exotel/incoming or /webhooks/plivo/answer)
   └── Opens Bidirectional Audio WebSocket (/ws/telephony/exotel or /ws/telephony/plivo)
         │
         ▼
   ┌──────────────────────────────────────────────────────────┐
   │  CallAnsweringAgent Backend (FastAPI + WebSocket Hub)    │
   │                                                          │
   │  1. Audio Ingestion (Exotel 8kHz PCM slin / Plivo mulaw) │
   │  2. Speech-to-Text (STT) / Gemini / OpenAI / Local VAD   │
   │  3. Conversational AI (Prompt + User Quick Replies)      │
   │  4. Text-to-Speech (TTS) -> Stream audio back + `clear`  │
   │  5. Live Broadcast -> Mobile App & Web Console           │
   │  6. Post-Call Summarizer ("Green Card" Intent + Action)  │
   └──────────────────────────────────────────────────────────┘
         │                                       ▲
         ▼ (Real-time JSON over WS)              │ (Quick Reply / Take Over / Hang Up)
   Mobile Companion App (React Native / Expo) & Web Console
```

---

## 3. Feature Parity Checklist vs. `myequal.ai`

| Equal AI Feature | Reverse-Engineered Behavior | Our Implementation |
| :--- | :--- | :--- |
| **Auto-Answer on Busy / No Answer** | `*61*`, `*67*`, `*62*` forward to Cloud DID | Carrier MMI Wizard + Exotel & Plivo webhooks |
| **Callback Greeting ("Unable to attend")** | AI greets caller on owner's behalf, states callback promise, asks name & reason | Configurable persona & greeting (`ai_engine.py`) |
| **Live Transcript Feed** | Real-time caller + AI bubbles streamed to phone while call is active | `/ws/dashboard` broadcasts `transcript_turn` events live |
| **"Green Card" Intent Display** | Highlighted card showing caller identity, category (`Delivery`, `Personal`, `Work`, `Urgent`, `Spam`), and 1-line summary | Structured intent extractor in `ai_engine.py` + UI badge |
| **Quick Replies & Custom Prompts** | Owner taps preset chip (*"Leave at gate"*, *"Call back in 15 mins"*) or types instruction mid-call; AI speaks it immediately | `inject_instruction` command over WebSocket -> AI speaks/adapts |
| **One-Tap Call Takeover** | Owner joins/transfers live call to their mobile number (`tel:` / SIP bridge) | `takeover` endpoint + telephony Call Transfer / Bridge hook + Simulator mic takeover |
| **Spam & Category Filtering** | Identifies promotional/loan/credit card calls and marks/terminates politely | Keyword + LLM spam classifier & configurable auto-reject categories |
| **Post-Call Recording & History** | Persistent call log with summary, transcript, and callback button | SQLite `calls` + `turns` tables + one-tap callback |

---

## 4. Telephony Protocol Details Implemented

### Exotel (Voicebot Applet / AgentStream)
* **Audio format:** 16-bit mono little-endian linear PCM (`slin`) at 8 kHz (or 16/24 kHz via `?sample-rate=`), Base64-encoded.
* **Chunk alignment:** Outbound audio chunks padded/aligned to multiples of **320 bytes** (min 3.2 KB, max 100 KB).
* **Events:** `connected`, `start`, `media`, `dtmf`, `stop` (inbound) and `media`, `clear` (barge-in interruption), `mark` (outbound).

### Plivo (`<Stream>` XML)
* **Answer URL (`/webhooks/plivo/answer`):** Returns `<Response><Stream bidirectional="true" audioTrack="inbound">wss://...</Stream></Response>`.
* **Events:** `start` (`audio/x-mulaw` 8kHz), `media` (Base64 audio), `dtmf`, `stop`, and outbound `playAudio` / `clearAudio`.
