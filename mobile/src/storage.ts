import AsyncStorage from "@react-native-async-storage/async-storage";
import { AgentSettings, CallRecord } from "./api";

export type AppRunMode = "standalone" | "cloud";

const KEYS = {
  SETTINGS: "call_agent_settings_v1",
  CALLS: "call_agent_calls_v1",
  RUN_MODE: "call_agent_run_mode_v1",
  CLOUD_URL: "call_agent_cloud_url_v1",
};

export const DEFAULT_LOCAL_SETTINGS: AgentSettings = {
  owner_name: "Padam",
  owner_phone: "+919876543210",
  assistant_name: "Equal AI Assistant",
  callback_eta: "sometime",
  custom_greeting: "",
  language: "Hinglish",
  auto_detect_language: true,
  auto_hangup_spam: true,
  spam_categories: ["Loans", "Credit Cards", "Insurance", "Real Estate", "Telemarketing"],
  quick_replies: [
    "Tell them I will call back in 15 minutes",
    "Ask them to leave the parcel at the gate",
    "Ask them to send details on WhatsApp",
    "Tell them I am in a meeting right now",
  ],
  carrier: "jio",
  virtual_number: "",
  telephony_provider: "exotel",
  ring_timeout_seconds: 15,
  ai_provider: "auto",
  gemini_api_key: "",
  openai_api_key: "",
};

export async function loadLocalSettings(): Promise<AgentSettings> {
  const raw = await AsyncStorage.getItem(KEYS.SETTINGS);
  if (!raw) return DEFAULT_LOCAL_SETTINGS;
  try {
    const parsed = { ...DEFAULT_LOCAL_SETTINGS, ...JSON.parse(raw) };
    if (parsed.virtual_number === "+918047000000") {
      parsed.virtual_number = "";
    }
    return parsed;
  } catch {
    return DEFAULT_LOCAL_SETTINGS;
  }
}

export async function saveLocalSettings(settings: AgentSettings): Promise<void> {
  await AsyncStorage.setItem(KEYS.SETTINGS, JSON.stringify(settings));
}

export async function loadLocalCalls(): Promise<CallRecord[]> {
  const raw = await AsyncStorage.getItem(KEYS.CALLS);
  if (!raw) return [];
  try {
    return JSON.parse(raw) as CallRecord[];
  } catch {
    return [];
  }
}

export async function saveLocalCalls(calls: CallRecord[]): Promise<void> {
  await AsyncStorage.setItem(KEYS.CALLS, JSON.stringify(calls.slice(0, 60)));
}

export async function loadRunConfig(defaultCloudUrl: string): Promise<{ mode: AppRunMode; cloudUrl: string }> {
  const [mode, cloudUrl] = await Promise.all([
    AsyncStorage.getItem(KEYS.RUN_MODE),
    AsyncStorage.getItem(KEYS.CLOUD_URL),
  ]);
  const resolvedUrl =
    !cloudUrl || cloudUrl.includes("your-app.onrender.com") ? defaultCloudUrl : cloudUrl;
  return {
    mode: mode === "standalone" ? "standalone" : "cloud",
    cloudUrl: resolvedUrl,
  };
}

export async function saveRunConfig(mode: AppRunMode, cloudUrl: string): Promise<void> {
  await Promise.all([
    AsyncStorage.setItem(KEYS.RUN_MODE, mode),
    AsyncStorage.setItem(KEYS.CLOUD_URL, cloudUrl),
  ]);
}
