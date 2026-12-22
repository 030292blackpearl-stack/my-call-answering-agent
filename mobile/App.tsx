import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  KeyboardAvoidingView,
  Linking,
  Platform,
  ScrollView,
  StatusBar as RNStatusBar,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaProvider, SafeAreaView, useSafeAreaInsets } from "react-native-safe-area-context";
import * as Speech from "expo-speech";
import { StatusBar } from "expo-status-bar";
import {
  AgentSettings,
  AIProviderChoice,
  apiRequest,
  CallRecord,
  MMIConfigResponse,
  SupportedLanguage,
  toWebSocketUrl,
} from "./src/api";
import { buildLocalMmiConfig, isValidForwardingNumber } from "./src/mmi";
import {
  buildOnDeviceGreeting,
  runOnDeviceAiTurn,
  verifyOnDeviceApiKey,
} from "./src/onDeviceAi";
import {
  AppRunMode,
  DEFAULT_LOCAL_SETTINGS,
  loadLocalCalls,
  loadLocalSettings,
  loadRunConfig,
  saveLocalCalls,
  saveLocalSettings,
  saveRunConfig,
} from "./src/storage";

type TabKey = "live" | "calls" | "forwarding" | "setup";

const LANGUAGES: SupportedLanguage[] = ["English", "Hindi", "Hinglish"];
const AI_PROVIDERS: { id: AIProviderChoice; label: string }[] = [
  { id: "auto", label: "Auto" },
  { id: "gemini", label: "Gemini" },
  { id: "openai", label: "OpenAI" },
  { id: "local", label: "Offline" },
];
const CARRIERS: { id: string; label: string }[] = [
  { id: "jio", label: "Jio" },
  { id: "airtel", label: "Airtel" },
  { id: "vi", label: "Vi" },
  { id: "bsnl", label: "BSNL" },
  { id: "generic", label: "Other" },
];

const DEFAULT_CLOUD_URL = "https://call-answering-agent.onrender.com";

export default function App() {
  return (
    <SafeAreaProvider>
      <MainApp />
    </SafeAreaProvider>
  );
}

function MainApp() {
  const insets = useSafeAreaInsets();
  const topOffset = insets.top > 0 ? 0 : Platform.OS === "android" ? Math.max(RNStatusBar.currentHeight || 28, 28) : 0;
  const [tab, setTab] = useState<TabKey>("live");
  const [runMode, setRunMode] = useState<AppRunMode>("cloud");
  const [cloudUrl, setCloudUrl] = useState<string>(DEFAULT_CLOUD_URL);
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [voiceOn, setVoiceOn] = useState<boolean>(true);
  const [calls, setCalls] = useState<CallRecord[]>([]);
  const [activeCall, setActiveCall] = useState<CallRecord | null>(null);
  const [settings, setSettings] = useState<AgentSettings>(DEFAULT_LOCAL_SETTINGS);
  const [mmi, setMmi] = useState<MMIConfigResponse>(() =>
    buildLocalMmiConfig(DEFAULT_LOCAL_SETTINGS.carrier, DEFAULT_LOCAL_SETTINGS.virtual_number)
  );
  const [customInstruction, setCustomInstruction] = useState<string>("");
  const [simCallerInput, setSimCallerInput] = useState<string>("");
  const [showKeys, setShowKeys] = useState<boolean>(false);
  const [keyStatusMsg, setKeyStatusMsg] = useState<string>("");

  const wsRef = useRef<WebSocket | null>(null);
  const pendingInstructionRef = useRef<string | undefined>(undefined);
  const lastSpokenTurnIdRef = useRef<number>(0);

  const speakOut = useCallback(
    (text: string) => {
      if (!voiceOn || !text) return;
      const hasDevanagari = /[\u0900-\u097F]/.test(text);
      Speech.stop();
      Speech.speak(text, {
        language: hasDevanagari || settings.language === "Hindi" ? "hi-IN" : "en-IN",
        rate: 1.0,
      });
    },
    [voiceOn, settings.language]
  );

  const loadAll = useCallback(async () => {
    const runCfg = await loadRunConfig(DEFAULT_CLOUD_URL);
    setRunMode(runCfg.mode);
    setCloudUrl(runCfg.cloudUrl);

    const localS = await loadLocalSettings();
    const localC = await loadLocalCalls();
    setSettings(localS);
    setCalls(localC);
    setMmi(buildLocalMmiConfig(localS.carrier, localS.virtual_number, localS.ring_timeout_seconds));

    if (runCfg.mode === "cloud" && runCfg.cloudUrl && !runCfg.cloudUrl.includes("your-app.onrender.com")) {
      try {
        const [s, c] = await Promise.all([
          apiRequest<AgentSettings>(runCfg.cloudUrl, "/api/settings"),
          apiRequest<CallRecord[]>(runCfg.cloudUrl, "/api/calls?limit=30"),
        ]);
        const merged: AgentSettings = {
          ...localS,
          ...s,
          gemini_api_key: s.gemini_api_key || localS.gemini_api_key,
          openai_api_key: s.openai_api_key || localS.openai_api_key,
          virtual_number: s.virtual_number === "+918047000000" ? localS.virtual_number : s.virtual_number || localS.virtual_number,
        };
        setSettings(merged);
        setCalls(c);
        const live = c.find((item) => item.status === "active_ai" || item.status === "taken_over") || c[0] || null;
        setActiveCall(live);
        setMmi(buildLocalMmiConfig(merged.carrier, merged.virtual_number, merged.ring_timeout_seconds));
      } catch {
        // Fall back gracefully to local on-device storage
      }
    } else {
      const live = localC.find((item) => item.status === "active_ai" || item.status === "taken_over") || localC[0] || null;
      setActiveCall(live);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (runMode !== "cloud" || !cloudUrl || cloudUrl.includes("your-app.onrender.com")) {
      setWsConnected(false);
      return;
    }
    let closedByUser = false;
    const ws = new WebSocket(toWebSocketUrl(cloudUrl, "/ws/dashboard"));
    wsRef.current = ws;

    ws.onopen = () => setWsConnected(true);
    ws.onclose = () => {
      if (!closedByUser) setWsConnected(false);
    };
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "snapshot") {
          setSettings(msg.payload.settings);
          setCalls(msg.payload.calls || []);
        } else if (["call_started", "call_updated", "call_ended"].includes(msg.type)) {
          const updated: CallRecord = msg.payload;
          setActiveCall(updated);
          setCalls((prev) => {
            const exists = prev.some((x) => x.id === updated.id);
            if (!exists) return [updated, ...prev];
            return prev.map((x) => (x.id === updated.id ? updated : x));
          });
        } else if (msg.type === "settings_updated") {
          setSettings(msg.payload);
        }
      } catch {
        // ignore malformed frames
      }
    };

    return () => {
      closedByUser = true;
      ws.close();
    };
  }, [runMode, cloudUrl]);

  const persistCallUpdate = async (updated: CallRecord) => {
    setActiveCall(updated);
    setCalls((prev) => {
      const next = prev.some((x) => x.id === updated.id)
        ? prev.map((x) => (x.id === updated.id ? updated : x))
        : [updated, ...prev];
      saveLocalCalls(next);
      return next;
    });
  };

  const isCallLive = useMemo(
    () => activeCall?.status === "active_ai" || activeCall?.status === "taken_over",
    [activeCall]
  );

  const handleStartTestCall = async () => {
    lastSpokenTurnIdRef.current = 0;
    if (runMode === "cloud") {
      try {
        const res = await apiRequest<{ call: CallRecord; assistant_greeting: string }>(
          cloudUrl,
          "/api/calls/simulate",
          {
            method: "POST",
            body: JSON.stringify({ caller_number: "+919811122334", trigger_reason: "no_answer" }),
          }
        );
        await persistCallUpdate(res.call);
        speakOut(res.assistant_greeting);
        setTab("live");
        return;
      } catch (e: any) {
        Alert.alert("Cloud Unreachable — Running On-Device", e?.message || "Switched to standalone mode");
      }
    }

    const now = new Date().toISOString();
    const callId = `local_${Date.now()}`;
    const greeting = buildOnDeviceGreeting(settings);
    const newCall: CallRecord = {
      id: callId,
      caller_number: "+919811122334",
      caller_name: "Unknown Caller",
      trigger_reason: "no_answer",
      provider: "on-device",
      status: "active_ai",
      category: "Unknown",
      caller_purpose: "",
      owner_report: "",
      intent_headline: "Waiting for caller's name & purpose...",
      summary: `AI greeted caller in ${settings.language}.`,
      is_urgent: false,
      is_spam: false,
      started_at: now,
      duration_seconds: 0,
      turns: [{ id: 1, call_id: callId, speaker: "assistant", text: greeting, created_at: now }],
    };
    await persistCallUpdate(newCall);
    speakOut(greeting);
    setTab("live");
  };

  const handleSendQuickReply = async (instruction: string) => {
    if (!activeCall || !instruction.trim()) return;
    const clean = instruction.trim();
    if (runMode === "cloud" && activeCall.provider !== "on-device") {
      const res = await apiRequest<{ call: CallRecord; spoken_reply: string }>(
        cloudUrl,
        `/api/calls/${activeCall.id}/quick-reply`,
        { method: "POST", body: JSON.stringify({ instruction: clean }) }
      );
      await persistCallUpdate(res.call);
      speakOut(res.spoken_reply);
      setCustomInstruction("");
      return;
    }

    const now = new Date().toISOString();
    const spoken =
      settings.language === "Hindi"
        ? `${settings.owner_name} ने संदेश दिया है: ${clean}।`
        : settings.language === "Hinglish"
        ? `${settings.owner_name} ne message diya hai: ${clean}.`
        : `${settings.owner_name} asked me to tell you: ${clean}.`;
    pendingInstructionRef.current = clean;
    const nextId = (activeCall.turns[activeCall.turns.length - 1]?.id || 0) + 1;
    const updated: CallRecord = {
      ...activeCall,
      turns: [
        ...activeCall.turns,
        { id: nextId, call_id: activeCall.id, speaker: "system", text: `Instruction: ${clean}`, created_at: now },
        { id: nextId + 1, call_id: activeCall.id, speaker: "assistant", text: spoken, created_at: now },
      ],
    };
    await persistCallUpdate(updated);
    speakOut(spoken);
    setCustomInstruction("");
  };

  const handleSimulateCallerSpeech = async () => {
    if (!activeCall || !simCallerInput.trim()) return;
    const text = simCallerInput.trim();
    setSimCallerInput("");

    if (runMode === "cloud" && activeCall.provider !== "on-device") {
      const res = await apiRequest<{ call: CallRecord; assistant_reply: string }>(
        cloudUrl,
        `/api/calls/${activeCall.id}/utterance`,
        { method: "POST", body: JSON.stringify({ text }) }
      );
      await persistCallUpdate(res.call);
      speakOut(res.assistant_reply);
      return;
    }

    const now = new Date().toISOString();
    const nextId = (activeCall.turns[activeCall.turns.length - 1]?.id || 0) + 1;
    const callerTurn = { id: nextId, call_id: activeCall.id, speaker: "caller" as const, text, created_at: now };

    if (activeCall.status === "taken_over") {
      await persistCallUpdate({ ...activeCall, turns: [...activeCall.turns, callerTurn] });
      return;
    }

    const pending = pendingInstructionRef.current;
    pendingInstructionRef.current = undefined;
    const ai = await runOnDeviceAiTurn(activeCall, text, settings, pending);
    const aiTurn = {
      id: nextId + 1,
      call_id: activeCall.id,
      speaker: "assistant" as const,
      text: ai.replyText,
      created_at: new Date().toISOString(),
    };
    const updated: CallRecord = {
      ...activeCall,
      caller_name: ai.callerName,
      category: ai.category,
      caller_purpose: ai.callerPurpose,
      owner_report: ai.ownerReport,
      intent_headline: ai.intentHeadline,
      summary: ai.summary,
      is_urgent: ai.isUrgent,
      is_spam: ai.isSpam,
      status: ai.shouldHangup ? (ai.isSpam ? "spam_blocked" : "completed") : activeCall.status,
      ended_at: ai.shouldHangup ? new Date().toISOString() : activeCall.ended_at,
      turns: [...activeCall.turns, callerTurn, aiTurn],
    };
    await persistCallUpdate(updated);
    speakOut(ai.replyText);
  };

  const handleTakeover = async () => {
    if (!activeCall) return;
    if (runMode === "cloud" && activeCall.provider !== "on-device") {
      const res = await apiRequest<{ message: string }>(
        cloudUrl,
        `/api/calls/${activeCall.id}/takeover`,
        { method: "POST" }
      );
      Alert.alert("Call Takeover", res.message);
      await loadAll();
      return;
    }
    const nextId = (activeCall.turns[activeCall.turns.length - 1]?.id || 0) + 1;
    await persistCallUpdate({
      ...activeCall,
      status: "taken_over",
      turns: [
        ...activeCall.turns,
        {
          id: nextId,
          call_id: activeCall.id,
          speaker: "system",
          text: `${settings.owner_name} took over the call.`,
          created_at: new Date().toISOString(),
        },
      ],
    });
  };

  const handleEndCall = async () => {
    if (!activeCall) return;
    Speech.stop();
    if (runMode === "cloud" && activeCall.provider !== "on-device") {
      const ended = await apiRequest<CallRecord>(cloudUrl, `/api/calls/${activeCall.id}/end`, {
        method: "POST",
      });
      await persistCallUpdate(ended);
      return;
    }
    const nextId = (activeCall.turns[activeCall.turns.length - 1]?.id || 0) + 1;
    await persistCallUpdate({
      ...activeCall,
      status: activeCall.is_spam ? "spam_blocked" : "completed",
      ended_at: new Date().toISOString(),
      turns: [
        ...activeCall.turns,
        { id: nextId, call_id: activeCall.id, speaker: "system", text: "Call ended.", created_at: new Date().toISOString() },
      ],
    });
  };

  const handleSaveSetup = async () => {
    await saveLocalSettings(settings);
    await saveRunConfig(runMode, cloudUrl.trim());
    setMmi(buildLocalMmiConfig(settings.carrier, settings.virtual_number, settings.ring_timeout_seconds));

    if (runMode === "cloud" && cloudUrl.trim()) {
      try {
        const synced = await apiRequest<AgentSettings>(cloudUrl.trim(), "/api/settings", {
          method: "PATCH",
          body: JSON.stringify(settings),
        });
        setSettings(synced);
        await saveLocalSettings(synced);
        Alert.alert("Saved & Synced", "API keys and settings saved on phone and synced to your 24/7 cloud server.");
        return;
      } catch (e: any) {
        Alert.alert("Saved Locally", `Saved on phone. Cloud sync failed: ${e?.message || "check URL"}`);
        return;
      }
    }
    Alert.alert("Saved On Phone", "Your API key and settings are saved on this device. No PC needed!");
  };

  const handleVerifyKey = async () => {
    const useGemini = settings.ai_provider === "gemini" || (settings.ai_provider === "auto" && !!settings.gemini_api_key.trim());
    const targetProvider = useGemini ? "gemini" : "openai";
    const keyToTest = useGemini ? settings.gemini_api_key : settings.openai_api_key;
    if (!keyToTest.trim()) {
      setKeyStatusMsg("No API key entered — running with built-in offline English/Hindi/Hinglish engine.");
      return;
    }
    setKeyStatusMsg(`Testing ${targetProvider} API key...`);
    const res = await verifyOnDeviceApiKey(targetProvider, keyToTest);
    setKeyStatusMsg(res.message);
  };

  const dialUri = (uri: string) => {
    Linking.openURL(uri).catch(() =>
      Alert.alert("Dialer Unavailable", "Copy the MMI code and dial it from your Phone app.")
    );
  };

  return (
    <SafeAreaView style={[styles.safe, { paddingTop: topOffset }]} edges={["top", "bottom", "left", "right"]}>
      <StatusBar style="light" />
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <View style={styles.header}>
          <View style={{ flex: 1, marginRight: 8 }}>
            <Text style={styles.title}>Equal AI Clone</Text>
            <Text style={styles.subtitle} numberOfLines={1}>
              {runMode === "standalone"
                ? "Standalone On-Device (No PC Needed)"
                : wsConnected
                ? "24/7 Cloud Server Connected"
                : "Cloud Mode (Offline / Reconnecting)"}
            </Text>
          </View>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <TouchableOpacity
              style={styles.voiceBtn}
              onPress={() => setVoiceOn((v) => !v)}
            >
              <Text style={styles.voiceBtnText}>{voiceOn ? "Voice ON" : "Mute"}</Text>
            </TouchableOpacity>
            <TouchableOpacity style={styles.testBtn} onPress={handleStartTestCall}>
              <Text style={styles.testBtnText}>+ Test Call</Text>
            </TouchableOpacity>
          </View>
        </View>

      <View style={styles.tabBar}>
        {(
          [
            ["live", "Live"],
            ["calls", "Calls"],
            ["forwarding", "Forwarding"],
            ["setup", "API & Setup"],
          ] as [TabKey, string][]
        ).map(([key, label]) => (
          <TouchableOpacity
            key={key}
            style={[styles.tabBtn, tab === key && styles.tabBtnActive]}
            onPress={() => setTab(key)}
          >
            <Text style={[styles.tabText, tab === key && styles.tabTextActive]}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>

      <ScrollView style={styles.scroll} contentContainerStyle={styles.scrollInner}>
        {tab === "live" && (
          <View>
            {!activeCall ? (
              <View style={styles.card}>
                <Text style={styles.cardTitle}>Ready on Mobile (PC Not Required)</Text>
                <Text style={styles.muted}>
                  Add your Gemini or OpenAI API key in the "API & Setup" tab, then tap "+ Test Call" to hear the AI
                  talk dynamically in English, Hindi, or Hinglish and report the caller's exact purpose.
                </Text>
              </View>
            ) : (
              <View>
                <View style={styles.greenCard}>
                  <View style={styles.rowBetween}>
                    <Text style={styles.badge}>{activeCall.category}</Text>
                    <Text style={styles.statusTag}>{activeCall.status.toUpperCase()}</Text>
                  </View>
                  <Text style={styles.callerHeading}>
                    {activeCall.caller_name} ({activeCall.caller_number})
                  </Text>
                  <Text style={styles.intentText}>
                    {activeCall.owner_report || activeCall.intent_headline}
                  </Text>
                  {!!activeCall.caller_purpose && (
                    <Text style={styles.purposeSubtext}>Purpose: {activeCall.caller_purpose}</Text>
                  )}
                </View>

                <View style={styles.actionRow}>
                  <TouchableOpacity
                    style={[styles.actionBtn, styles.takeoverBtn, !isCallLive && styles.disabledBtn]}
                    disabled={activeCall.status !== "active_ai"}
                    onPress={handleTakeover}
                  >
                    <Text style={styles.actionBtnDarkText}>Take Over Call</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[styles.actionBtn, styles.endBtn, !isCallLive && styles.disabledBtn]}
                    disabled={!isCallLive}
                    onPress={handleEndCall}
                  >
                    <Text style={styles.actionBtnText}>End Call</Text>
                  </TouchableOpacity>
                </View>

                <View style={styles.card}>
                  <Text style={styles.cardTitle}>Live Transcript</Text>
                  {activeCall.turns.map((turn) => (
                    <View
                      key={turn.id}
                      style={[
                        styles.turnBubble,
                        turn.speaker === "caller"
                          ? styles.callerBubble
                          : turn.speaker === "system"
                          ? styles.systemBubble
                          : styles.assistantBubble,
                      ]}
                    >
                      <Text style={styles.turnRole}>{turn.speaker.toUpperCase()}</Text>
                      <Text style={styles.turnText}>{turn.text}</Text>
                    </View>
                  ))}
                </View>

                {activeCall.status === "active_ai" && (
                  <View style={styles.card}>
                    <Text style={styles.cardTitle}>Quick Replies (AI Speaks Immediately)</Text>
                    <View style={styles.chipWrap}>
                      {settings.quick_replies.map((q) => (
                        <TouchableOpacity
                          key={q}
                          style={styles.chip}
                          onPress={() => handleSendQuickReply(q)}
                        >
                          <Text style={styles.chipText}>{q}</Text>
                        </TouchableOpacity>
                      ))}
                    </View>
                    <View style={styles.inputRow}>
                      <TextInput
                        style={styles.inputFlex}
                        value={customInstruction}
                        onChangeText={setCustomInstruction}
                        placeholder="Custom instruction to AI..."
                        placeholderTextColor="#6e8396"
                      />
                      <TouchableOpacity
                        style={styles.sendBtn}
                        onPress={() => handleSendQuickReply(customInstruction)}
                      >
                        <Text style={styles.actionBtnDarkText}>Ask AI</Text>
                      </TouchableOpacity>
                    </View>
                    <View style={styles.inputRow}>
                      <TextInput
                        style={styles.inputFlex}
                        value={simCallerInput}
                        onChangeText={setSimCallerInput}
                        placeholder="Type caller reply (EN / HI / Hinglish)..."
                        placeholderTextColor="#6e8396"
                      />
                      <TouchableOpacity style={styles.secondaryBtn} onPress={handleSimulateCallerSpeech}>
                        <Text style={styles.actionBtnText}>Caller</Text>
                      </TouchableOpacity>
                    </View>
                  </View>
                )}
              </View>
            )}
          </View>
        )}

        {tab === "calls" && (
          <View>
            {calls.length === 0 ? (
              <View style={styles.card}>
                <Text style={styles.muted}>No screened calls recorded on this phone yet.</Text>
              </View>
            ) : (
              calls.map((c) => (
                <TouchableOpacity
                  key={c.id}
                  style={styles.card}
                  onPress={() => {
                    setActiveCall(c);
                    setTab("live");
                  }}
                >
                  <View style={styles.rowBetween}>
                    <Text style={styles.cardTitle}>{c.caller_name}</Text>
                    <Text style={styles.badge}>{c.category}</Text>
                  </View>
                  <Text style={styles.muted}>{c.caller_number}</Text>
                  <Text style={styles.summaryText}>
                    {c.owner_report || c.summary || c.intent_headline}
                  </Text>
                  <View style={styles.rowBetween}>
                    <Text style={styles.muted}>Status: {c.status}</Text>
                    <TouchableOpacity onPress={() => dialUri(`tel:${c.caller_number}`)}>
                      <Text style={styles.linkText}>Call Back</Text>
                    </TouchableOpacity>
                  </View>
                </TouchableOpacity>
              ))
            )}
          </View>
        )}

        {tab === "forwarding" && (
          <View>
            <View style={styles.card}>
              <Text style={styles.cardTitle}>Reset / Turn Off Forwarding Anytime</Text>
              <Text style={styles.muted}>
                If declined calls say "number you called is invalid", dial ##002# immediately to restore normal calling.
              </Text>
              <TouchableOpacity
                style={[styles.actionBtn, styles.endBtn, { marginTop: 10 }]}
                onPress={() => dialUri(mmi.deactivate_all_tel_uri)}
              >
                <Text style={styles.actionBtnText}>
                  Turn Off Call Forwarding Now ({mmi.deactivate_all_code})
                </Text>
              </TouchableOpacity>
            </View>

            <View style={styles.card}>
              <Text style={styles.cardTitle}>1. Enter Your Active Exotel / Plivo Virtual Number</Text>
              <Text style={styles.muted}>
                Real SIM call forwarding requires an active cloud DID number from Exotel or Plivo linked to your 24/7
                cloud backend URL (see API &amp; Setup). Do not forward to an unconfigured number.
              </Text>
              <TextInput
                style={[styles.input, { marginTop: 8 }]}
                value={settings.virtual_number}
                onChangeText={async (v) => {
                  const next = { ...settings, virtual_number: v };
                  setSettings(next);
                  await saveLocalSettings(next);
                  setMmi(buildLocalMmiConfig(next.carrier, v, next.ring_timeout_seconds));
                }}
                placeholder="+91XXXXXXXXXX (from Exotel / Plivo)"
                placeholderTextColor="#6e8396"
                keyboardType="phone-pad"
              />
              {!isValidForwardingNumber(settings.virtual_number) && (
                <Text style={{ color: "#fbbf24", fontSize: 12, marginTop: 6 }}>
                  Enter a valid Exotel/Plivo DID number above before activating forwarding codes.
                </Text>
              )}

              <Text style={[styles.cardTitle, { marginTop: 14 }]}>
                2. Choose Your SIM Carrier ({mmi.carrier_name})
              </Text>
              <View style={styles.chipWrap}>
                {CARRIERS.map((c) => (
                  <TouchableOpacity
                    key={c.id}
                    style={[styles.chip, settings.carrier === c.id && styles.chipSelected]}
                    onPress={async () => {
                      const next = { ...settings, carrier: c.id };
                      setSettings(next);
                      await saveLocalSettings(next);
                      setMmi(buildLocalMmiConfig(c.id, next.virtual_number, next.ring_timeout_seconds));
                    }}
                  >
                    <Text style={styles.chipText}>{c.label}</Text>
                  </TouchableOpacity>
                ))}
              </View>
              <Text style={styles.muted}>{mmi.activate_all_note}</Text>
              {mmi.activate_codes.map((item) => (
                <View key={item.code} style={styles.mmiRow}>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.mmiTitle}>{item.condition}</Text>
                    <Text style={styles.muted}>{item.description}</Text>
                    <Text style={styles.codeText}>{item.code}</Text>
                  </View>
                  <TouchableOpacity
                    style={[
                      styles.sendBtn,
                      !isValidForwardingNumber(settings.virtual_number) && styles.disabledBtn,
                    ]}
                    onPress={() => {
                      if (!isValidForwardingNumber(settings.virtual_number)) {
                        Alert.alert(
                          "Virtual Number Required",
                          "First deploy the backend to Render/cloud, get an active virtual phone number from Exotel or Plivo, and enter it above."
                        );
                        return;
                      }
                      dialUri(item.tel_uri);
                    }}
                  >
                    <Text style={styles.actionBtnDarkText}>Activate</Text>
                  </TouchableOpacity>
                </View>
              ))}
            </View>

            <View style={styles.card}>
              <Text style={styles.cardTitle}>3. Phone Setup Checklist</Text>
              {(Platform.OS === "ios" ? mmi.ios_checklist : mmi.android_checklist).map((step, i) => (
                <Text key={i} style={[styles.muted, { marginTop: 6 }]}>
                  {i + 1}. {step}
                </Text>
              ))}
            </View>
          </View>
        )}

        {tab === "setup" && (
          <View>
            <View style={styles.card}>
              <Text style={styles.cardTitle}>API Keys (Stored Directly on Your Phone)</Text>
              <Text style={styles.muted}>
                Paste your Gemini or OpenAI API key below. In Standalone mode, your phone calls the AI directly—no PC
                needed!
              </Text>

              <Text style={styles.fieldLabel}>AI Provider</Text>
              <View style={styles.chipWrap}>
                {AI_PROVIDERS.map((p) => (
                  <TouchableOpacity
                    key={p.id}
                    style={[styles.chip, settings.ai_provider === p.id && styles.chipSelected]}
                    onPress={() => setSettings({ ...settings, ai_provider: p.id })}
                  >
                    <Text style={styles.chipText}>{p.label}</Text>
                  </TouchableOpacity>
                ))}
              </View>

              <View style={styles.rowBetween}>
                <Text style={styles.fieldLabel}>Gemini API Key</Text>
                <TouchableOpacity onPress={() => setShowKeys((s) => !s)}>
                  <Text style={styles.linkText}>{showKeys ? "Hide Keys" : "Show Keys"}</Text>
                </TouchableOpacity>
              </View>
              <TextInput
                style={styles.input}
                value={settings.gemini_api_key}
                onChangeText={(v) => setSettings({ ...settings, gemini_api_key: v })}
                placeholder="AIza..."
                placeholderTextColor="#6e8396"
                secureTextEntry={!showKeys}
                autoCapitalize="none"
              />

              <Text style={styles.fieldLabel}>OpenAI API Key (Optional)</Text>
              <TextInput
                style={styles.input}
                value={settings.openai_api_key}
                onChangeText={(v) => setSettings({ ...settings, openai_api_key: v })}
                placeholder="sk-..."
                placeholderTextColor="#6e8396"
                secureTextEntry={!showKeys}
                autoCapitalize="none"
              />

              <TouchableOpacity style={[styles.secondaryBtn, { paddingVertical: 10, marginTop: 10, alignItems: "center" }]} onPress={handleVerifyKey}>
                <Text style={styles.actionBtnText}>Verify API Key</Text>
              </TouchableOpacity>
              {!!keyStatusMsg && <Text style={[styles.muted, { marginTop: 6, color: "#18c97e" }]}>{keyStatusMsg}</Text>}
            </View>

            <View style={styles.card}>
              <Text style={styles.cardTitle}>Independent Run Mode (No PC Needed)</Text>
              <View style={styles.chipWrap}>
                <TouchableOpacity
                  style={[styles.chip, runMode === "standalone" && styles.chipSelected]}
                  onPress={() => setRunMode("standalone")}
                >
                  <Text style={styles.chipText}>Standalone On-Device (PC Off)</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.chip, runMode === "cloud" && styles.chipSelected]}
                  onPress={() => setRunMode("cloud")}
                >
                  <Text style={styles.chipText}>24/7 Cloud Server (Real SIM Calls)</Text>
                </TouchableOpacity>
              </View>

              {runMode === "cloud" && (
                <View>
                  <Text style={styles.fieldLabel}>24/7 Cloud Backend URL (Render / Railway / VPS)</Text>
                  <TextInput
                    style={styles.input}
                    value={cloudUrl}
                    onChangeText={setCloudUrl}
                    placeholder="https://your-app.onrender.com"
                    placeholderTextColor="#6e8396"
                    autoCapitalize="none"
                  />
                  <Text style={styles.fieldLabel}>Cloud Virtual Number (Exotel / Plivo DID)</Text>
                  <TextInput
                    style={styles.input}
                    value={settings.virtual_number}
                    onChangeText={(v) => setSettings({ ...settings, virtual_number: v })}
                  />
                </View>
              )}

              <Text style={styles.fieldLabel}>Preferred AI Language</Text>
              <View style={styles.chipWrap}>
                {LANGUAGES.map((lang) => (
                  <TouchableOpacity
                    key={lang}
                    style={[styles.chip, settings.language === lang && styles.chipSelected]}
                    onPress={() => setSettings({ ...settings, language: lang })}
                  >
                    <Text style={styles.chipText}>{lang}</Text>
                  </TouchableOpacity>
                ))}
              </View>
              <View style={styles.switchRow}>
                <Text style={styles.fieldLabel}>Auto-match Caller Language (EN / HI / Hinglish)</Text>
                <Switch
                  value={settings.auto_detect_language}
                  onValueChange={(v) => setSettings({ ...settings, auto_detect_language: v })}
                />
              </View>

              <Text style={styles.fieldLabel}>Your Name</Text>
              <TextInput
                style={styles.input}
                value={settings.owner_name}
                onChangeText={(v) => setSettings({ ...settings, owner_name: v })}
              />
              <Text style={styles.fieldLabel}>Callback ETA Phrase</Text>
              <TextInput
                style={styles.input}
                value={settings.callback_eta}
                onChangeText={(v) => setSettings({ ...settings, callback_eta: v })}
              />
              <View style={styles.switchRow}>
                <Text style={styles.fieldLabel}>Auto-hangup Spam Calls</Text>
                <Switch
                  value={settings.auto_hangup_spam}
                  onValueChange={(v) => setSettings({ ...settings, auto_hangup_spam: v })}
                />
              </View>

              <TouchableOpacity style={[styles.sendBtn, { marginTop: 16 }]} onPress={handleSaveSetup}>
                <Text style={styles.actionBtnDarkText}>Save API Key &amp; Setup</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}
      </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: "#0b1116" },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: "#243442",
  },
  title: { color: "#eef4f8", fontSize: 18, fontWeight: "700" },
  subtitle: { color: "#18c97e", fontSize: 11, marginTop: 2 },
  voiceBtn: { backgroundColor: "#19252f", borderWidth: 1, borderColor: "#243442", paddingHorizontal: 10, paddingVertical: 10, borderRadius: 8 },
  voiceBtnText: { color: "#eef4f8", fontWeight: "600", fontSize: 12 },
  testBtn: { backgroundColor: "#18c97e", paddingHorizontal: 14, paddingVertical: 10, borderRadius: 8 },
  testBtnText: { color: "#041d11", fontWeight: "700", fontSize: 13 },
  tabBar: { flexDirection: "row", padding: 8, gap: 6, borderBottomWidth: 1, borderBottomColor: "#243442" },
  tabBtn: { flex: 1, paddingVertical: 8, borderRadius: 8, alignItems: "center" },
  tabBtnActive: { backgroundColor: "#19252f" },
  tabText: { color: "#8ea3b5", fontWeight: "600", fontSize: 12 },
  tabTextActive: { color: "#eef4f8" },
  scroll: { flex: 1 },
  scrollInner: { padding: 16, paddingBottom: 40, gap: 12 },
  card: {
    backgroundColor: "#121b22",
    borderWidth: 1,
    borderColor: "#243442",
    borderRadius: 12,
    padding: 14,
    marginBottom: 12,
  },
  greenCard: {
    backgroundColor: "#112b22",
    borderWidth: 1,
    borderColor: "#18c97e",
    borderRadius: 12,
    padding: 14,
    marginBottom: 12,
  },
  cardTitle: { color: "#eef4f8", fontSize: 15, fontWeight: "700", marginBottom: 6 },
  callerHeading: { color: "#eef4f8", fontSize: 17, fontWeight: "700", marginTop: 6 },
  intentText: { color: "#d5f5e5", marginTop: 4, fontSize: 14, fontWeight: "600" },
  purposeSubtext: { color: "#9ee8c5", marginTop: 4, fontSize: 13 },
  muted: { color: "#8ea3b5", fontSize: 13 },
  summaryText: { color: "#eef4f8", marginVertical: 6, fontSize: 13 },
  badge: {
    backgroundColor: "#18c97e",
    color: "#041d11",
    fontWeight: "800",
    fontSize: 11,
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: 6,
    overflow: "hidden",
  },
  statusTag: { color: "#8ea3b5", fontSize: 11, fontWeight: "700" },
  rowBetween: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  actionRow: { flexDirection: "row", gap: 10, marginBottom: 12 },
  actionBtn: { flex: 1, paddingVertical: 11, borderRadius: 10, alignItems: "center" },
  takeoverBtn: { backgroundColor: "#f59e0b" },
  endBtn: { backgroundColor: "#ef4444" },
  disabledBtn: { opacity: 0.4 },
  actionBtnText: { color: "#ffffff", fontWeight: "700" },
  actionBtnDarkText: { color: "#091711", fontWeight: "700" },
  turnBubble: { padding: 10, borderRadius: 8, marginTop: 8 },
  assistantBubble: { backgroundColor: "#19252f", borderLeftWidth: 3, borderLeftColor: "#18c97e" },
  callerBubble: { backgroundColor: "#172a3a", borderRightWidth: 3, borderRightColor: "#38bdf8" },
  systemBubble: { backgroundColor: "transparent", paddingVertical: 2 },
  turnRole: { color: "#8ea3b5", fontSize: 10, fontWeight: "700", marginBottom: 2 },
  turnText: { color: "#eef4f8", fontSize: 14 },
  chipWrap: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 10 },
  chip: { backgroundColor: "#19252f", borderWidth: 1, borderColor: "#243442", borderRadius: 8, padding: 8 },
  chipSelected: { backgroundColor: "#113827", borderColor: "#18c97e" },
  chipText: { color: "#eef4f8", fontSize: 12 },
  inputRow: { flexDirection: "row", gap: 8, marginTop: 8 },
  inputFlex: {
    flex: 1,
    backgroundColor: "#19252f",
    color: "#eef4f8",
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderWidth: 1,
    borderColor: "#243442",
  },
  sendBtn: { backgroundColor: "#18c97e", borderRadius: 8, paddingHorizontal: 14, justifyContent: "center", alignItems: "center", paddingVertical: 10 },
  secondaryBtn: { backgroundColor: "#243442", borderRadius: 8, paddingHorizontal: 14, justifyContent: "center" },
  linkText: { color: "#18c97e", fontWeight: "700", fontSize: 12 },
  mmiRow: { flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: "#243442" },
  mmiTitle: { color: "#eef4f8", fontWeight: "700", fontSize: 14 },
  codeText: { color: "#18c97e", fontFamily: Platform.OS === "ios" ? "Menlo" : "monospace", marginTop: 4 },
  fieldLabel: { color: "#8ea3b5", fontSize: 12, fontWeight: "600", marginTop: 10, marginBottom: 4 },
  input: {
    backgroundColor: "#19252f",
    color: "#eef4f8",
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 9,
    borderWidth: 1,
    borderColor: "#243442",
  },
  switchRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 12 },
});
