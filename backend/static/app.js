const state = {
  activeCall: null,
  settings: null,
  voiceTtsEnabled: true,
  lastSpokenTurnId: 0,
  ws: null,
};

const els = {
  wsBadge: document.getElementById("wsBadge"),
  aiBadge: document.getElementById("aiBadge"),
  quickLangSelect: document.getElementById("quickLangSelect"),
  toggleVoiceBtn: document.getElementById("toggleVoiceBtn"),
  simCallerNumber: document.getElementById("simCallerNumber"),
  simTrigger: document.getElementById("simTrigger"),
  startSimCallBtn: document.getElementById("startSimCallBtn"),
  liveStatusPill: document.getElementById("liveStatusPill"),
  liveCallerTitle: document.getElementById("liveCallerTitle"),
  liveCallerMeta: document.getElementById("liveCallerMeta"),
  takeoverBtn: document.getElementById("takeoverBtn"),
  endCallBtn: document.getElementById("endCallBtn"),
  greenCardCategory: document.getElementById("greenCardCategory"),
  greenCardHeadline: document.getElementById("greenCardHeadline"),
  greenCardPurpose: document.getElementById("greenCardPurpose"),
  transcriptBox: document.getElementById("transcriptBox"),
  quickRepliesRow: document.getElementById("quickRepliesRow"),
  speakerMode: document.getElementById("speakerMode"),
  utteranceInput: document.getElementById("utteranceInput"),
  micBtn: document.getElementById("micBtn"),
  sendUtteranceBtn: document.getElementById("sendUtteranceBtn"),
  historyList: document.getElementById("historyList"),
  refreshHistoryBtn: document.getElementById("refreshHistoryBtn"),
  mmiCarrier: document.getElementById("mmiCarrier"),
  mmiVirtualNumber: document.getElementById("mmiVirtualNumber"),
  mmiRingTimeout: document.getElementById("mmiRingTimeout"),
  refreshMmiBtn: document.getElementById("refreshMmiBtn"),
  mmiCodesContainer: document.getElementById("mmiCodesContainer"),
  mmiDeactivateCode: document.getElementById("mmiDeactivateCode"),
  copyDeactivateBtn: document.getElementById("copyDeactivateBtn"),
  iosChecklist: document.getElementById("iosChecklist"),
  androidChecklist: document.getElementById("androidChecklist"),
  setOwnerName: document.getElementById("setOwnerName"),
  setOwnerPhone: document.getElementById("setOwnerPhone"),
  setCallbackEta: document.getElementById("setCallbackEta"),
  setLanguage: document.getElementById("setLanguage"),
  setAutoDetectLanguage: document.getElementById("setAutoDetectLanguage"),
  setTelephony: document.getElementById("setTelephony"),
  setVirtualNum: document.getElementById("setVirtualNum"),
  setAiProvider: document.getElementById("setAiProvider"),
  setGeminiKey: document.getElementById("setGeminiKey"),
  setOpenaiKey: document.getElementById("setOpenaiKey"),
  setCustomGreeting: document.getElementById("setCustomGreeting"),
  setAutoHangupSpam: document.getElementById("setAutoHangupSpam"),
  saveSettingsBtn: document.getElementById("saveSettingsBtn"),
  verifyAiKeyBtn: document.getElementById("verifyAiKeyBtn"),
  saveSettingsStatus: document.getElementById("saveSettingsStatus"),
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
}

function speakText(text) {
  if (!state.voiceTtsEnabled || !("speechSynthesis" in window) || !text) return;
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  const hasDevanagari = /[\u0900-\u097F]/.test(text);
  utter.lang = hasDevanagari || state.settings?.language === "Hindi" ? "hi-IN" : "en-IN";
  utter.rate = 1.02;
  window.speechSynthesis.speak(utter);
}

function initTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "history") loadHistory();
      if (btn.dataset.tab === "forwarding") loadMmi();
    });
  });
}

function renderQuickReplies() {
  const replies = state.settings?.quick_replies || [];
  els.quickRepliesRow.innerHTML = "";
  replies.forEach((text) => {
    const btn = document.createElement("button");
    btn.className = "btn btn-chip";
    btn.textContent = text;
    btn.disabled = !state.activeCall || state.activeCall.status !== "active_ai";
    btn.addEventListener("click", async () => {
      if (!state.activeCall) return;
      const data = await api(`/api/calls/${state.activeCall.id}/quick-reply`, {
        method: "POST",
        body: JSON.stringify({ instruction: text }),
      });
      setActiveCall(data.call);
    });
    els.quickRepliesRow.appendChild(btn);
  });
}

function setActiveCall(call) {
  state.activeCall = call;
  if (!call) {
    els.liveStatusPill.textContent = "No Active Call";
    els.liveStatusPill.className = "pill pill-muted";
    els.liveCallerTitle.textContent = "Waiting for a call...";
    els.liveCallerMeta.textContent = "Start a simulated call or forward a real PSTN call via Exotel/Plivo.";
    els.takeoverBtn.disabled = true;
    els.endCallBtn.disabled = true;
    els.utteranceInput.disabled = true;
    els.micBtn.disabled = true;
    els.sendUtteranceBtn.disabled = true;
    renderQuickReplies();
    return;
  }

  const isLive = call.status === "active_ai" || call.status === "taken_over";
  els.liveCallerTitle.textContent = `${call.caller_name} (${call.caller_number})`;
  els.liveCallerMeta.textContent = `Provider: ${call.provider} | Trigger: ${call.trigger_reason.replace("_", " ")}`;

  const statusMap = {
    active_ai: ["AI Answering Live", "pill pill-green"],
    taken_over: ["Owner Taken Over", "pill pill-warning"],
    completed: ["Call Completed", "pill pill-muted"],
    spam_blocked: ["Spam Blocked", "pill pill-danger"],
  };
  const [label, cls] = statusMap[call.status] || [call.status, "pill pill-muted"];
  els.liveStatusPill.textContent = label;
  els.liveStatusPill.className = cls;

  els.greenCardCategory.textContent = call.category || "Unknown";
  els.greenCardHeadline.textContent =
    call.owner_report || call.intent_headline || call.summary || "Screening...";
  els.greenCardPurpose.textContent = call.caller_purpose
    ? `Specific Purpose: ${call.caller_purpose}`
    : "AI is asking caller for their specific purpose...";

  els.takeoverBtn.disabled = call.status !== "active_ai";
  els.endCallBtn.disabled = !isLive;
  els.utteranceInput.disabled = !isLive;
  els.micBtn.disabled = !isLive;
  els.sendUtteranceBtn.disabled = !isLive;

  if (call.status === "taken_over" && els.speakerMode.value === "instruction") {
    els.speakerMode.value = "owner";
  }

  els.transcriptBox.innerHTML = "";
  (call.turns || []).forEach((turn) => {
    const div = document.createElement("div");
    div.className = `bubble ${turn.speaker}`;
    if (turn.speaker !== "system") {
      const meta = document.createElement("div");
      meta.className = "bubble-meta";
      meta.textContent = turn.speaker.toUpperCase();
      div.appendChild(meta);
    }
    const body = document.createElement("div");
    body.textContent = turn.text;
    div.appendChild(body);
    els.transcriptBox.appendChild(div);

    if (turn.speaker === "assistant" && turn.id > state.lastSpokenTurnId) {
      state.lastSpokenTurnId = turn.id;
      speakText(turn.text);
    }
  });
  els.transcriptBox.scrollTop = els.transcriptBox.scrollHeight;
  renderQuickReplies();
}

async function loadSettings() {
  const settings = await api("/api/settings");
  state.settings = settings;
  els.setOwnerName.value = settings.owner_name;
  els.setOwnerPhone.value = settings.owner_phone;
  els.setCallbackEta.value = settings.callback_eta;
  els.setLanguage.value = settings.language;
  els.quickLangSelect.value = settings.language;
  els.setAutoDetectLanguage.checked = Boolean(settings.auto_detect_language);
  els.setTelephony.value = settings.telephony_provider;
  els.setVirtualNum.value = settings.virtual_number;
  els.setAiProvider.value = settings.ai_provider || "auto";
  els.setGeminiKey.value = settings.gemini_api_key || "";
  els.setOpenaiKey.value = settings.openai_api_key || "";
  els.setCustomGreeting.value = settings.custom_greeting;
  els.setAutoHangupSpam.checked = settings.auto_hangup_spam;
  els.mmiCarrier.value = settings.carrier;
  els.mmiVirtualNumber.value = settings.virtual_number;
  els.mmiRingTimeout.value = settings.ring_timeout_seconds;
  renderQuickReplies();
}

async function loadHealth() {
  const h = await api("/health");
  els.aiBadge.textContent = `AI: ${h.ai_provider.toUpperCase()}`;
}

async function loadHistory() {
  const calls = await api("/api/calls?limit=40");
  els.historyList.innerHTML = "";
  if (!calls.length) {
    els.historyList.innerHTML = '<div class="empty-state">No screened calls recorded yet.</div>';
    return;
  }
  calls.forEach((c) => {
    const item = document.createElement("div");
    item.className = "history-item";
    item.innerHTML = `
      <div>
        <strong>${c.caller_name}</strong> <span class="muted">(${c.caller_number})</span>
        <span class="pill ${c.is_spam ? "pill-danger" : "pill-green"}">${c.category}</span>
        <div class="muted" style="margin-top:4px;">${c.summary || c.intent_headline}</div>
        <div class="muted" style="font-size:0.76rem;margin-top:4px;">Status: ${c.status} | Turns: ${(c.turns || []).length}</div>
      </div>
      <div style="display:flex;gap:8px;">
        <button class="btn btn-secondary inspect-btn">Open</button>
      </div>
    `;
    item.querySelector(".inspect-btn").addEventListener("click", () => {
      state.lastSpokenTurnId = Number.MAX_SAFE_INTEGER;
      setActiveCall(c);
      document.querySelector('[data-tab="live"]').click();
    });
    els.historyList.appendChild(item);
  });
}

async function loadMmi() {
  const carrier = els.mmiCarrier.value;
  const vnum = encodeURIComponent(els.mmiVirtualNumber.value || "+918047000000");
  const timeout = els.mmiRingTimeout.value || 15;
  const mmi = await api(`/api/mmi?carrier=${carrier}&virtual_number=${vnum}&ring_timeout_seconds=${timeout}`);
  els.mmiCodesContainer.innerHTML = "";
  mmi.activate_codes.forEach((item) => {
    const div = document.createElement("div");
    div.className = "mmi-item";
    div.innerHTML = `
      <div>
        <strong>${item.condition}</strong>
        <div class="muted">${item.description}</div>
        <div style="margin-top:6px;"><code>${item.code}</code></div>
      </div>
      <button class="btn btn-secondary copy-mmi-btn">Copy Code</button>
    `;
    div.querySelector(".copy-mmi-btn").addEventListener("click", () => {
      navigator.clipboard?.writeText(item.code);
    });
    els.mmiCodesContainer.appendChild(div);
  });
  els.mmiDeactivateCode.textContent = mmi.deactivate_all_code;
  els.iosChecklist.innerHTML = mmi.ios_checklist.map((x) => `<li>${x}</li>`).join("");
  els.androidChecklist.innerHTML = mmi.android_checklist.map((x) => `<li>${x}</li>`).join("");
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws/dashboard`);
  state.ws = ws;
  ws.onopen = () => {
    els.wsBadge.textContent = "Live WS Connected";
    els.wsBadge.className = "pill pill-green";
  };
  ws.onclose = () => {
    els.wsBadge.textContent = "WS Reconnecting...";
    els.wsBadge.className = "pill pill-warning";
    setTimeout(connectWs, 2500);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "snapshot") {
      const live = (msg.payload.calls || []).find((c) => c.status === "active_ai" || c.status === "taken_over");
      if (live) setActiveCall(live);
    } else if (["call_started", "call_updated", "call_ended"].includes(msg.type)) {
      if (!state.activeCall || state.activeCall.id === msg.payload.id || msg.type === "call_started") {
        setActiveCall(msg.payload);
      }
    } else if (msg.type === "settings_updated") {
      state.settings = msg.payload;
      renderQuickReplies();
    }
  };
}

async function sendComposerText() {
  const text = els.utteranceInput.value.trim();
  if (!text || !state.activeCall) return;
  els.utteranceInput.value = "";
  const mode = els.speakerMode.value;
  if (mode === "caller") {
    const data = await api(`/api/calls/${state.activeCall.id}/utterance`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });
    setActiveCall(data.call);
  } else if (mode === "instruction") {
    const data = await api(`/api/calls/${state.activeCall.id}/quick-reply`, {
      method: "POST",
      body: JSON.stringify({ instruction: text }),
    });
    setActiveCall(data.call);
  } else {
    const call = await api(`/api/calls/${state.activeCall.id}/owner-speak`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });
    setActiveCall(call);
  }
}

function setupMic() {
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) {
    els.micBtn.title = "SpeechRecognition not supported in this browser";
    return;
  }
  els.micBtn.addEventListener("click", () => {
    const rec = new SpeechRec();
    rec.lang = state.settings?.language === "Hindi" ? "hi-IN" : "en-IN";
    rec.interimResults = false;
    els.micBtn.textContent = "Listening...";
    rec.onresult = async (event) => {
      const spoken = event.results[0][0].transcript;
      els.utteranceInput.value = spoken;
      await sendComposerText();
    };
    rec.onend = () => {
      els.micBtn.textContent = "Mic";
    };
    rec.start();
  });
}

async function init() {
  initTabs();
  setupMic();
  await Promise.all([loadHealth(), loadSettings()]);
  connectWs();

  els.toggleVoiceBtn.addEventListener("click", () => {
    state.voiceTtsEnabled = !state.voiceTtsEnabled;
    els.toggleVoiceBtn.textContent = `Voice TTS: ${state.voiceTtsEnabled ? "ON" : "OFF"}`;
  });

  els.quickLangSelect.addEventListener("change", async () => {
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ language: els.quickLangSelect.value }),
    });
    await loadSettings();
  });

  els.startSimCallBtn.addEventListener("click", async () => {
    state.lastSpokenTurnId = 0;
    const data = await api("/api/calls/simulate", {
      method: "POST",
      body: JSON.stringify({
        caller_number: els.simCallerNumber.value.trim() || "+919811122334",
        trigger_reason: els.simTrigger.value,
      }),
    });
    setActiveCall(data.call);
  });

  document.querySelectorAll(".persona-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.lastSpokenTurnId = 0;
      const started = await api("/api/calls/simulate", {
        method: "POST",
        body: JSON.stringify({
          caller_number: btn.dataset.num,
          trigger_reason: els.simTrigger.value,
        }),
      });
      setActiveCall(started.call);
      const reply = await api(`/api/calls/${started.call.id}/utterance`, {
        method: "POST",
        body: JSON.stringify({ text: btn.dataset.text }),
      });
      setActiveCall(reply.call);
    });
  });

  els.sendUtteranceBtn.addEventListener("click", sendComposerText);
  els.utteranceInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendComposerText();
  });

  els.takeoverBtn.addEventListener("click", async () => {
    if (!state.activeCall) return;
    await api(`/api/calls/${state.activeCall.id}/takeover`, { method: "POST" });
    const updated = await api(`/api/calls/${state.activeCall.id}`);
    setActiveCall(updated);
  });

  els.endCallBtn.addEventListener("click", async () => {
    if (!state.activeCall) return;
    const updated = await api(`/api/calls/${state.activeCall.id}/end`, { method: "POST" });
    setActiveCall(updated);
  });

  els.refreshHistoryBtn.addEventListener("click", loadHistory);
  els.refreshMmiBtn.addEventListener("click", loadMmi);
  els.copyDeactivateBtn.addEventListener("click", () => {
    navigator.clipboard?.writeText(els.mmiDeactivateCode.textContent);
  });

  els.saveSettingsBtn.addEventListener("click", async () => {
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({
        owner_name: els.setOwnerName.value.trim(),
        owner_phone: els.setOwnerPhone.value.trim(),
        callback_eta: els.setCallbackEta.value.trim(),
        language: els.setLanguage.value,
        auto_detect_language: els.setAutoDetectLanguage.checked,
        telephony_provider: els.setTelephony.value,
        virtual_number: els.setVirtualNum.value.trim(),
        ai_provider: els.setAiProvider.value,
        gemini_api_key: els.setGeminiKey.value.trim(),
        openai_api_key: els.setOpenaiKey.value.trim(),
        custom_greeting: els.setCustomGreeting.value,
        auto_hangup_spam: els.setAutoHangupSpam.checked,
      }),
    });
    await Promise.all([loadSettings(), loadHealth()]);
    els.saveSettingsStatus.textContent = "Saved!";
    setTimeout(() => (els.saveSettingsStatus.textContent = ""), 2500);
  });

  els.verifyAiKeyBtn.addEventListener("click", async () => {
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({
        ai_provider: els.setAiProvider.value,
        gemini_api_key: els.setGeminiKey.value.trim(),
        openai_api_key: els.setOpenaiKey.value.trim(),
      }),
    });
    const res = await api("/api/ai/test", { method: "POST" });
    els.saveSettingsStatus.textContent = res.message;
  });
}

init();
