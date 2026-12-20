# Mobile Device Setup Guide (Standalone & 24/7 Independent Mode)

You do **NOT** need to keep your PC running to use **CallAnsweringAgent**.

There are two independent ways to run it on your phone:
1. **Standalone On-Device Mode (Zero PC, Zero Server):** Built directly into the mobile app (`mobile/src/onDeviceAi.ts`). Paste your **Gemini** or **OpenAI** API key inside the **API & Setup** tab on your phone, and the app runs English/Hindi/Hinglish conversations, speaks replies aloud, and stores call logs on your phone.
2. **24/7 Cloud Mode for Real SIM Calls (Zero PC Needed):** For real GSM cellular calls forwarded by your carrier (`*61*`, `*67*`, `*62*`), telecom providers (Exotel/Plivo) must send incoming call audio to a 24/7 HTTPS/WSS URL. Deploy `backend/` once to **Render** (using the included `render.yaml` + `Dockerfile`), enter that URL in the mobile app's **API & Setup** tab, and turn your PC off forever.

> **Important Android/iOS OS Limitation:** Neither Android nor iOS allows any third-party app APK to inject AI voice audio directly into a live cellular SIM call on-device without carrier/cloud telephony forwarding. That is why even `myequal.ai` (Equal AI) uses **Carrier Conditional Call Forwarding (`*61*`, `*67*`, `*62*`) -> Cloud Telephony (Exotel/Plivo) -> Mobile App**.

---

## Option 1: Get the Android `.apk` File (No Android Studio Needed)

Because this Windows machine does not have Java JDK or the Android SDK installed locally, use either **Expo EAS Cloud Build** or **GitHub Actions** (already configured in this repo):

### Method A — Expo EAS Cloud Build (1 Command)
```powershell
cd d:\Padam_Work\AI\CallAnsweringAgent\mobile
npm.cmd install
npx.cmd eas-cli login
npx.cmd eas-cli build -p android --profile preview
```
When the cloud build finishes (~5–10 minutes), Expo prints a direct QR code & `.apk` download link you can install straight onto your Android phone.

### Method B — GitHub Actions (Included Workflow)
Push this repository to GitHub and run the **Build Android APK** workflow (`.github/workflows/build-android-apk.yml`). It runs `expo prebuild` + `./gradlew assembleRelease` on Ubuntu CI and attaches `CallAnsweringAgent-release-apk` (`app-release.apk`) as a downloadable artifact.

### Method C — Instant Run via Expo Go (No APK Build Wait)
```powershell
cd d:\Padam_Work\AI\CallAnsweringAgent\mobile
npm.cmd install
npx.cmd expo start
```
Install **Expo Go** on Android/iOS and scan the QR code.

---

## Option 2: Add Your API Key Inside the Mobile App

1. Open the app and tap the **API & Setup** tab.
2. Select **AI Provider** (`Auto`, `Gemini`, `OpenAI`, or `Offline`).
3. Paste your **Gemini API Key** (`AIza...`) or **OpenAI API Key** (`sk-...`).
4. Tap **Verify API Key** to test it directly from your phone.
5. Choose **Standalone On-Device (PC Off)** (or **24/7 Cloud Server** if you deployed `backend/` to Render).
6. Pick your **Preferred AI Language** (`Hinglish`, `English`, or `Hindi`), set **Your Name** and **Callback ETA**, and tap **Save API Key & Setup**.

---

## Option 3: Deploy Backend 24/7 to Render (For Real SIM Calls With PC Off)

1. Push this repo to GitHub.
2. Go to [Render](https://render.com/) -> **New +** -> **Blueprint** -> select your repo (it automatically detects `render.yaml` and `backend/Dockerfile`).
3. Set `PUBLIC_BASE_URL` to your Render URL (e.g. `https://call-answering-agent.onrender.com`), plus your Exotel/Plivo keys if using real PSTN calls.
4. In the mobile app's **API & Setup** tab:
   - Switch to **24/7 Cloud Server (Real SIM Calls)**.
   - Enter `https://call-answering-agent.onrender.com`.
   - Tap **Save API Key & Setup** (this syncs your API key and language preferences to the cloud server too).
5. In Exotel/Plivo, point your DID webhook to `https://<your-render-url>/webhooks/exotel/incoming` (or `/webhooks/plivo/answer`).
6. In the app's **Forwarding** tab, pick your SIM carrier (**Jio / Airtel / Vi / BSNL**) and tap **Activate** on `*61*`, `*67*`, and `*62*`. Dial `##002#` anytime to disable forwarding.
