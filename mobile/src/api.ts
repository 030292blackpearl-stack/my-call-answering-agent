export type CallStatus = "ringing" | "active_ai" | "taken_over" | "completed" | "spam_blocked";
export type CallCategory = "Personal" | "Delivery" | "Work" | "Urgent" | "Spam" | "Unknown";
export type SupportedLanguage = "English" | "Hindi" | "Hinglish";
export type AIProviderChoice = "auto" | "gemini" | "openai" | "local";

export interface TranscriptTurn {
  id: number;
  call_id: string;
  speaker: "caller" | "assistant" | "owner" | "system";
  text: string;
  created_at: string;
}

export interface CallRecord {
  id: string;
  caller_number: string;
  caller_name: string;
  trigger_reason: string;
  provider: string;
  status: CallStatus;
  category: CallCategory;
  caller_purpose: string;
  owner_report: string;
  intent_headline: string;
  summary: string;
  is_urgent: boolean;
  is_spam: boolean;
  started_at: string;
  ended_at?: string | null;
  duration_seconds: number;
  turns: TranscriptTurn[];
}

export interface AgentSettings {
  owner_name: string;
  owner_phone: string;
  assistant_name: string;
  callback_eta: string;
  custom_greeting: string;
  language: SupportedLanguage;
  auto_detect_language: boolean;
  auto_hangup_spam: boolean;
  spam_categories: string[];
  quick_replies: string[];
  carrier: string;
  virtual_number: string;
  telephony_provider: "exotel" | "plivo";
  ring_timeout_seconds: number;
  ai_provider: AIProviderChoice;
  gemini_api_key: string;
  openai_api_key: string;
}

export interface MMICodeItem {
  condition: string;
  description: string;
  code: string;
  tel_uri: string;
}

export interface MMIConfigResponse {
  carrier_id: string;
  carrier_name: string;
  virtual_number: string;
  ring_timeout_seconds: number;
  activate_codes: MMICodeItem[];
  activate_all_note: string;
  deactivate_all_code: string;
  deactivate_all_tel_uri: string;
  ios_checklist: string[];
  android_checklist: string[];
}

export async function apiRequest<T>(baseUrl: string, path: string, init?: RequestInit): Promise<T> {
  const cleanBase = baseUrl.replace(/\/+$/, "");
  const res = await fetch(`${cleanBase}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    throw new Error(`API ${res.status}: ${await res.text()}`);
  }
  return (await res.json()) as T;
}

export function toWebSocketUrl(baseUrl: string, path: string): string {
  const cleanBase = baseUrl.replace(/\/+$/, "");
  const wsBase = cleanBase.replace(/^https:\/\//i, "wss://").replace(/^http:\/\//i, "ws://");
  return `${wsBase}${path}`;
}
