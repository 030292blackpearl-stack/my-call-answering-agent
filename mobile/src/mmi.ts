import { MMICodeItem, MMIConfigResponse } from "./api";

const CARRIERS: Record<string, { name: string; note: string }> = {
  jio: {
    name: "Reliance Jio",
    note: "Dial each code from your Jio SIM so unanswered or declined calls forward to your AI number.",
  },
  airtel: {
    name: "Bharti Airtel",
    note: "Dial each code from your Airtel SIM to activate carrier conditional call forwarding.",
  },
  vi: {
    name: "Vi (Vodafone Idea)",
    note: "Dial each code from your Vi SIM to activate carrier conditional call forwarding.",
  },
  bsnl: {
    name: "BSNL",
    note: "Dial each standard GSM forwarding code from your BSNL SIM.",
  },
  generic: {
    name: "Other GSM Carrier",
    note: "Standard 3GPP GSM/LTE conditional call forwarding codes.",
  },
};

export function isValidForwardingNumber(virtualNumber: string): boolean {
  const cleaned = virtualNumber.replace(/[^\d+]/g, "");
  return cleaned.length >= 10 && cleaned !== "+918047000000";
}

export function buildLocalMmiConfig(
  carrierId: string,
  virtualNumber: string,
  ringTimeoutSeconds = 15
): MMIConfigResponse {
  const cid = CARRIERS[carrierId] ? carrierId : "generic";
  const meta = CARRIERS[cid];
  const cleaned = virtualNumber.replace(/[^\d+]/g, "") || "<YOUR_EXOTEL_OR_PLIVO_NUMBER>";

  const noAnswer = `*61*${cleaned}**${ringTimeoutSeconds}#`;
  const busy = `*67*${cleaned}#`;
  const unreachable = `*62*${cleaned}#`;
  const deactivate = "##002#";

  const activate_codes: MMICodeItem[] = [
    {
      condition: "When Unanswered (No Reply)",
      description: `Forwards to your AI if you don't pick up within ${ringTimeoutSeconds}s.`,
      code: noAnswer,
      tel_uri: `tel:${encodeURIComponent(noAnswer)}`,
    },
    {
      condition: "When Declined / Busy (Send to AI)",
      description: "Tap Decline when a call rings to send the caller directly to AI.",
      code: busy,
      tel_uri: `tel:${encodeURIComponent(busy)}`,
    },
    {
      condition: "When Unreachable / Phone Off",
      description: "Forwards to your AI when phone is switched off or out of network.",
      code: unreachable,
      tel_uri: `tel:${encodeURIComponent(unreachable)}`,
    },
  ];

  return {
    carrier_id: cid,
    carrier_name: meta.name,
    virtual_number: cleaned,
    ring_timeout_seconds: ringTimeoutSeconds,
    activate_codes,
    activate_all_note: meta.note,
    deactivate_all_code: deactivate,
    deactivate_all_tel_uri: `tel:${encodeURIComponent(deactivate)}`,
    ios_checklist: [
      "Settings -> Phone -> Live Voicemail -> Turn OFF.",
      "Settings -> Phone -> Silence Unknown Callers -> Turn OFF.",
      "Tap Activate on each MMI code above to set carrier forwarding.",
      "Always dial ##002# before removing the app.",
    ],
    android_checklist: [
      "Select the SIM slot you want screened when dialing MMI codes.",
      "Set Battery Optimization to Unrestricted for this app.",
      "Tap Decline on any incoming call to route it immediately via *67*.",
      "Always dial ##002# before removing the app.",
    ],
  };
}
