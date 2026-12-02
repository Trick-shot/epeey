// Mirror of apps/messaging/text.py: Beem only accepts the plain SMS alphabet (GSM-7), so the
// server converts every message before sending. Count and preview the converted text here too.
const GSM7 = "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà";
const GSM7_EXT = "^{}\\[~]|€";
const LOOKALIKES: Record<string, string> = {
  "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "´": "'", "`": "'",
  "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"', "«": '"', "»": '"',
  "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
  "…": "...", "•": "-", "·": "-",
  " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ",
  "​": "", "‌": "", "‍": "", "﻿": "", "️": "", "\t": " ",
};
const inGsm = (c: string) => GSM7.includes(c) || GSM7_EXT.includes(c);
export function toGsm7(text: string) {
  const out = [...text].map((c) => inGsm(c) ? c : c in LOOKALIKES ? LOOKALIKES[c] : [...c.normalize("NFKD")].filter(inGsm).join("")).join("");
  return out.replace(/ {2,}/g, " ").replace(/ +\n/g, "\n");
}
export function segments(text: string) {
  const sent = toGsm7(text);
  const length = [...sent].reduce((n, c) => n + (GSM7_EXT.includes(c) ? 2 : 1), 0);
  return { characters: length, segments: length <= 160 ? 1 : Math.ceil(length / 153), encoding: "GSM-7", converted: sent !== text };
}
