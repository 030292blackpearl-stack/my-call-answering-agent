import { AgentSettings, CallCategory, CallRecord, SupportedLanguage } from "./api";

export interface OnDeviceAIResult {
  replyText: string;
  callerName: string;
  category: CallCategory;
  callerPurpose: string;
  ownerReport: string;
  intentHeadline: string;
  isUrgent: boolean;
  isSpam: boolean;
  shouldHangup: boolean;
  summary: string;
}

const HINGLISH_MARKERS = [
  "haan",
  "nahi",
  "nhi",
  "kya",
  "kaise",
  "kab",
  "bhai",
  "yaar",
  "bol raha",
  "bol rahi",
  "kaam tha",
  "zaroori",
  "mera naam",
  "main ",
  "aap",
  "sham ko",
  "kal",
  "aaj",
  "baat karni",
  "parcel",
];

const VAGUE_PHRASES = [
  "just wanted to talk",
  "wanted to talk",
  "ek kaam tha",
  "kuch kaam tha",
  "baat karni thi",
  "aise hi",
];

export function buildOnDeviceGreeting(settings: AgentSettings): string {
  if (settings.custom_greeting.trim()) {
    return settings.custom_greeting.trim();
  }
  if (settings.language === "Hindi") {
    return `नमस्ते, ${settings.owner_name} अभी आपका कॉल नहीं उठा पा रहे हैं और ${settings.callback_eta} में आपको वापस कॉल करेंगे। कृपया बताइए आप कौन बोल रहे हैं और कॉल करने का क्या कारण है?`;
  }
  if (settings.language === "Hinglish") {
    return `Hi, ${settings.owner_name} abhi call attend nahi kar pa rahe hain aur aapko ${settings.callback_eta} mein call back karenge. Kya aap apna naam aur call karne ka purpose bata sakte hain?`;
  }
  return `Hi, ${settings.owner_name} is not able to attend your call right now and will call you back in ${settings.callback_eta}. May I know who is calling and the purpose of your call?`;
}

function detectLanguage(text: string, settings: AgentSettings): SupportedLanguage {
  if (!settings.auto_detect_language) return settings.language;
  if (/[\u0900-\u097F]/.test(text)) return "Hindi";
  const lowered = ` ${text.toLowerCase()} `;
  if (HINGLISH_MARKERS.some((m) => lowered.includes(` ${m}`) || lowered.includes(`${m} `))) {
    return "Hinglish";
  }
  return settings.language;
}

function extractName(text: string, fallbackName: string): string {
  const patterns = [
    /\b(?:my name is|this is|i am|i'm|im)\s+([A-Za-z]{2,25}(?:\s+[A-Za-z]{2,25})?)/i,
    /\b(?:mera naam|main|mein)\s+([A-Za-z]{2,25})\s+(?:hai|bol raha|bol rahi|hu|hoon)/i,
  ];
  const blocked = new Set(["calling", "here", "from", "speaking", "urgent", "delivery", "ek", "kuch"]);
  for (const p of patterns) {
    const m = text.match(p);
    if (m && m[1]) {
      const parts = m[1].trim().split(/\s+/);
      if (parts[0] && !blocked.has(parts[0].toLowerCase())) {
        const clean = parts.length > 1 && blocked.has(parts[1].toLowerCase()) ? [parts[0]] : parts;
        return clean.map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()).join(" ");
      }
    }
  }
  return fallbackName;
}

function extractPurpose(text: string, existingPurpose: string): string {
  const trimmed = text.trim();
  const lowered = trimmed.toLowerCase();
  if (["hi", "hello", "hey", "namaste", "haan"].includes(lowered.replace(/[^\w]/g, ""))) {
    return existingPurpose;
  }
  if (VAGUE_PHRASES.some((v) => lowered.includes(v)) && trimmed.split(/\s+/).length <= 6) {
    return existingPurpose;
  }
  const stripped = trimmed
    .replace(
      /^(?:hi|hello|hey|namaste)[,!\s]*(?:my name is|this is|i am|i'm|mera naam|main)\s+[A-Za-z\u0900-\u097F]+(?:\s+(?:bol raha|bol rahi|hoon|hu|hai))?[,.\s-]*/i,
      ""
    )
    .trim();
  if (!stripped || stripped.length < 6) return existingPurpose;
  if (existingPurpose && !existingPurpose.toLowerCase().includes(stripped.toLowerCase())) {
    return `${existingPurpose}; ${stripped}`;
  }
  return stripped;
}

function localFallback(
  call: CallRecord,
  callerText: string,
  settings: AgentSettings,
  pendingInstruction?: string
): OnDeviceAIResult {
  const lang = detectLanguage(callerText, settings);
  const callerName = extractName(callerText, call.caller_name);
  const purpose = extractPurpose(callerText, call.caller_purpose);
  const lower = callerText.toLowerCase();

  const isSpam = /(credit card|personal loan|insurance|lucky draw|promotional|लोन|क्रेडिट कार्ड)/.test(lower);
  const isUrgent = /(urgent|emergency|hospital|accident|asap|zaroori|turant|जरूरी|अर्जेंट)/.test(lower);
  const isDelivery = /(delivery|parcel|package|amazon|flipkart|swiggy|zomato|gate|पार्सल|डिलीवरी)/.test(lower);
  const isWork = /(meeting|interview|office|client|project|bank|appointment|ऑफिस|मीटिंग)/.test(lower);

  const category: CallCategory = isSpam && !isUrgent
    ? "Spam"
    : isDelivery
    ? "Delivery"
    : isUrgent
    ? "Urgent"
    : isWork
    ? "Work"
    : call.category !== "Unknown"
    ? call.category
    : "Personal";

  let reply = "";
  let shouldHangup = false;

  if (pendingInstruction) {
    reply =
      lang === "Hindi"
        ? `${settings.owner_name} ने अभी संदेश भेजा है: ${pendingInstruction}। क्या कुछ और बताना है?`
        : lang === "Hinglish"
        ? `${settings.owner_name} ne abhi message diya hai: ${pendingInstruction}. Kya kuch aur add karna hai?`
        : `${settings.owner_name} asked me to tell you: ${pendingInstruction}. Anything else to add?`;
  } else if (isSpam && settings.auto_hangup_spam) {
    reply =
      lang === "Hindi"
        ? `धन्यवाद, लेकिन ${settings.owner_name} को अभी किसी प्रमोशनल ऑफर की आवश्यकता नहीं है। नमस्ते।`
        : lang === "Hinglish"
        ? `Thanks, par ${settings.owner_name} abhi kisi promotional ya loan/card offer mein interested nahi hain. Bye!`
        : `Thank you, however ${settings.owner_name} is not interested in promotional calls right now. Goodbye.`;
    shouldHangup = true;
  } else if (!purpose) {
    reply =
      lang === "Hindi"
        ? `जी धन्यवाद, कृपया बताएं कि आप किस विशेष काम या विषय के लिए कॉल कर रहे हैं ताकि मैं ${settings.owner_name} को बता सकूँ?`
        : lang === "Hinglish"
        ? `Thanks ${callerName === "Unknown Caller" ? "" : callerName}, aap kis specific purpose ke liye call kar rahe hain? Bata dijiye taaki main ${settings.owner_name} ko exact reason bata sakoon.`
        : `Thanks ${callerName === "Unknown Caller" ? "" : callerName}, could you share the specific purpose of your call for ${settings.owner_name}?`;
  } else {
    reply =
      lang === "Hindi"
        ? `धन्यवाद, मैंने नोट कर लिया है कि आपने '${purpose}' के लिए कॉल किया है। ${settings.owner_name} को यह बता दूँगा और वे ${settings.callback_eta} में कॉल करेंगे।`
        : lang === "Hinglish"
        ? `Got it! Maine note kar liya hai ki aapne '${purpose}' ke liye call kiya hai. Main ${settings.owner_name} ko bata dunga aur woh ${settings.callback_eta} mein call back karenge.`
        : `Got it! I've noted that you called regarding '${purpose}', and ${settings.owner_name} will call you back in ${settings.callback_eta}.`;
  }

  const ownerReport = isSpam
    ? `Blocked spam from ${callerName}: ${purpose || callerText}`
    : purpose
    ? `${callerName} told me they called regarding: ${purpose}`
    : `${callerName} called, asking for purpose...`;

  return {
    replyText: reply,
    callerName,
    category,
    callerPurpose: purpose,
    ownerReport,
    intentHeadline: ownerReport,
    isUrgent: isUrgent || call.is_urgent,
    isSpam: isSpam || call.is_spam,
    shouldHangup,
    summary: `${callerName} (${category}) told the AI: "${purpose || callerText}".`,
  };
}

export async function runOnDeviceAiTurn(
  call: CallRecord,
  callerText: string,
  settings: AgentSettings,
  pendingInstruction?: string
): Promise<OnDeviceAIResult> {
  const fallback = localFallback(call, callerText, settings, pendingInstruction);
  const geminiKey = (settings.gemini_api_key || "").trim();
  const openaiKey = (settings.openai_api_key || "").trim();
  const pref = settings.ai_provider || "auto";

  const provider =
    pref === "local"
      ? "local"
      : pref === "gemini"
      ? geminiKey
        ? "gemini"
        : "local"
      : pref === "openai"
      ? openaiKey
        ? "openai"
        : "local"
      : geminiKey
      ? "gemini"
      : openaiKey
      ? "openai"
      : "local";

  if (provider === "local") return fallback;

  const autoLangRule = settings.auto_detect_language
    ? "Match caller's language dynamically across English, Hindi (Devanagari), or Hinglish."
    : `Always reply strictly in ${settings.language}.`;

  const sysPrompt =
    `You are ${settings.assistant_name}, answering phone calls on behalf of ${settings.owner_name}. ` +
    `${settings.owner_name} cannot attend right now and will call back in ${settings.callback_eta}. ` +
    `Preferred language: ${settings.language}. ${autoLangRule} ` +
    `Ask who is calling and the SPECIFIC PURPOSE of calling dynamically in 1-2 short natural sentences. ` +
    (pendingInstruction ? `URGENT OWNER INSTRUCTION: ${pendingInstruction}. ` : "") +
    `Return ONLY valid JSON with keys: reply_text, caller_name, category (Personal|Delivery|Work|Urgent|Spam|Unknown), ` +
    `caller_purpose, owner_report, intent_headline, is_urgent (bool), is_spam (bool), should_hangup (bool), summary.`;

  const history = call.turns
    .slice(-10)
    .map((t) => `${t.speaker.toUpperCase()}: ${t.text}`)
    .concat(`CALLER: ${callerText}`)
    .join("\n");

  try {
    if (provider === "gemini") {
      const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(
        geminiKey
      )}`;
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          systemInstruction: { parts: [{ text: sysPrompt }] },
          contents: [{ role: "user", parts: [{ text: history }] }],
          generationConfig: { responseMimeType: "application/json", temperature: 0.4 },
        }),
      });
      if (!res.ok) return fallback;
      const data = await res.json();
      const raw = data?.candidates?.[0]?.content?.parts?.[0]?.text;
      if (!raw) return fallback;
      return parseResult(raw, fallback);
    }

    if (provider === "openai") {
      const res = await fetch("https://api.openai.com/v1/chat/completions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${openaiKey}`,
        },
        body: JSON.stringify({
          model: "gpt-4o-mini",
          response_format: { type: "json_object" },
          temperature: 0.4,
          messages: [
            { role: "system", content: sysPrompt },
            { role: "user", content: history },
          ],
        }),
      });
      if (!res.ok) return fallback;
      const data = await res.json();
      const raw = data?.choices?.[0]?.message?.content;
      if (!raw) return fallback;
      return parseResult(raw, fallback);
    }
  } catch {
    return fallback;
  }

  return fallback;
}

function parseResult(raw: string, fallback: OnDeviceAIResult): OnDeviceAIResult {
  try {
    const cleaned = raw.trim().replace(/^```(?:json)?\s*|\s*```$/g, "");
    const parsed = JSON.parse(cleaned);
    return {
      replyText: String(parsed.reply_text || fallback.replyText),
      callerName: String(parsed.caller_name || fallback.callerName),
      category: (parsed.category || fallback.category) as CallCategory,
      callerPurpose: String(parsed.caller_purpose || fallback.callerPurpose),
      ownerReport: String(parsed.owner_report || fallback.ownerReport),
      intentHeadline: String(parsed.intent_headline || fallback.intentHeadline),
      isUrgent: Boolean(parsed.is_urgent ?? fallback.isUrgent),
      isSpam: Boolean(parsed.is_spam ?? fallback.isSpam),
      shouldHangup: Boolean(parsed.should_hangup ?? fallback.shouldHangup),
      summary: String(parsed.summary || fallback.summary),
    };
  } catch {
    return fallback;
  }
}

export async function verifyOnDeviceApiKey(
  provider: "gemini" | "openai",
  apiKey: string
): Promise<{ ok: boolean; message: string }> {
  const key = apiKey.trim();
  if (!key) return { ok: false, message: "Please paste an API key first." };
  try {
    if (provider === "gemini") {
      const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(
        key
      )}`;
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contents: [{ role: "user", parts: [{ text: "Reply OK" }] }] }),
      });
      if (!res.ok) return { ok: false, message: `Gemini rejected key (HTTP ${res.status})` };
      return { ok: true, message: "Gemini API key verified directly from your phone!" };
    }
    const res = await fetch("https://api.openai.com/v1/chat/completions", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${key}`,
      },
      body: JSON.stringify({
        model: "gpt-4o-mini",
        messages: [{ role: "user", content: "Reply OK" }],
        max_tokens: 5,
      }),
    });
    if (!res.ok) return { ok: false, message: `OpenAI rejected key (HTTP ${res.status})` };
    return { ok: true, message: "OpenAI API key verified directly from your phone!" };
  } catch (err: any) {
    return { ok: false, message: `Network error: ${err?.message || "check internet"}` };
  }
}
