# CallAnsweringAgent — Equal AI (`myequal.ai`) Reverse-Engineered Clone

A full-stack personal AI phone-call answering agent inspired by **Equal AI (`myequal.ai`)**:
- Answers incoming calls when you are **unable to pick up** (`*61*`), **decline/delegate to AI** (`*67*`), or are **unreachable** (`*62*`).
- Immediately tells the caller that you are unable to attend the call right now and will call them back in some time, while screening their name, purpose, and urgency.
- Streams **live transcripts**, **Equal AI-style "Green Card" intent badges**, **Quick Replies**, and **one-tap Call Takeover** to both the **Web Console** and **React Native (Expo) Mobile App**.
- Includes **Exotel Voicebot Applet** & **Plivo `<Stream>` XML** adapters for India PSTN numbers, plus an out-of-the-box **Local Call Simulator** (with browser mic & voice TTS).

---

## Project Structure

- [docs/REVERSE_ENGINEERING_MYEQUALAI.md](docs/REVERSE_ENGINEERING_MYEQUALAI.md) — Technical breakdown of `myequal.ai` (CCF MMI codes, iOS/Android pitfalls, Exotel/Plivo WebSockets, AI pipeline).
- [docs/MOBILE_SETUP_GUIDE.md](docs/MOBILE_SETUP_GUIDE.md) — Step-by-step instructions to run the app on Android/iOS, connect Exotel/Plivo, and activate carrier forwarding.
- `backend/` — FastAPI + SQLite + WebSocket server, pluggable AI engine (`Gemini` / `OpenAI` / `Local fallback`), Exotel & Plivo telephony webhooks, and Web Call Simulator (`backend/static/`).
- `mobile/` — React Native (Expo) TypeScript companion app (`Live`, `Calls`, `Forwarding`, `Settings`).

---

## Quick Start (Backend + Web Call Simulator)

```powershell
cd d:\Padam_Work\AI\CallAnsweringAgent\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000` in your browser to test live AI call answering, voice TTS/mic simulation, quick replies, call takeover, and carrier MMI forwarding setup.

Optional `.env` configuration:
Copy `backend/.env.example` to `backend/.env` and set `GEMINI_API_KEY` or `OPENAI_API_KEY`, plus `EXOTEL_*` or `PLIVO_*` credentials when connecting a live Indian DID phone number.

### 1-Click Cloud Deploy (24/7 Without PC)

Deploy `backend/` to Render using your GitHub account:
- https://render.com/deploy?repo=https://github.com/030292blackpearl-stack/my-call-answering-agent

---

## Running Backend Tests

```powershell
cd d:\Padam_Work\AI\CallAnsweringAgent\backend
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Running the Mobile Companion App (Expo)

```powershell
cd d:\Padam_Work\AI\CallAnsweringAgent\mobile
npm.cmd install
npx.cmd expo start
```

In the **Settings** tab of the mobile app, set **Backend Server URL** to your PC's LAN IP (e.g., `http://192.168.1.10:8000`) or `http://10.0.2.2:8000` on Android Emulator.
