"""
What an SMS can carry, and turning any text into that.

Beem is sent `encoding: 0` (GSM-7, the plain SMS alphabet). Anything outside
that alphabet is refused outright ("Enter a plain text message only..."), it
is not quietly sent as Unicode. So every message is converted before it is
rendered, billed or sent:

- look-alike punctuation becomes the plain version (curly quotes, dashes,
  ellipsis, non-breaking spaces), so the text reads the same;
- accented letters outside the alphabet lose the accent (ê becomes e);
- anything left (emoji, other scripts) is dropped.

This also keeps every message at 160 characters per SMS instead of the 70 a
Unicode SMS allows, which halves the bill for the same words.

Keep frontend/src/pages/admin/Message.tsx (toGsm7, segments) in step with this.
"""

import re
import unicodedata

# GSM 03.38 basic set, plus the extension set (each extension character costs two).
GSM7 = frozenset(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXT = frozenset("^{}\\[~]|€")

# Characters people paste from phones, Word and WhatsApp, and their plain twins.
LOOKALIKES = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "´": "'", "`": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"', "«": '"', "»": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
    "…": "...", "•": "-", "·": "-",
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ",
    "​": "", "‌": "", "‍": "", "﻿": "", "️": "",
    "\t": " ",
}

_SPACES = re.compile(r" {2,}")
_SPACE_BEFORE_NEWLINE = re.compile(r" +\n")


def _plain(ch: str) -> str:
    if ch in GSM7 or ch in GSM7_EXT:
        return ch
    if ch in LOOKALIKES:
        return LOOKALIKES[ch]
    # ê -> e + combining circumflex: keep the parts the alphabet has, drop the accent.
    return "".join(part for part in unicodedata.normalize("NFKD", ch) if part in GSM7 or part in GSM7_EXT)


def to_gsm7(text: str) -> str:
    """The text as it will actually arrive on the guest's phone."""
    if not text:
        return text
    out = "".join(_plain(ch) for ch in text)
    # A dropped emoji can leave two spaces side by side ("Welcome Amina 🎉 link").
    return _SPACE_BEFORE_NEWLINE.sub("\n", _SPACES.sub(" ", out))


def is_gsm7(text: str) -> bool:
    return all(c in GSM7 or c in GSM7_EXT for c in text)


def sms_segments(text: str) -> dict:
    """Character and segment count of the text as it will be sent (after to_gsm7)."""
    sent = to_gsm7(text)
    length = sum(2 if c in GSM7_EXT else 1 for c in sent)
    segments = 1 if length <= 160 else -(-length // 153)
    return {"characters": length, "segments": segments, "encoding": "GSM-7", "converted": sent != text}
