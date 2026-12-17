"""Find vague quantity phrases ("thoda sa", "ek mutthi") in segments.

Rules, not ML: the vocabulary is small and known, and rules are easy to test.
Both Devanagari and romanized spellings are covered.
"""

from __future__ import annotations

import re

from .models import Cue, Segment
from .transcript import normalize

WINDOW_SECONDS = 2.0

# kind -> phrase variants (longest first within a kind is handled by sorting below)
CUE_PHRASES: dict[str, list[str]] = {
    "small_amount": [
        "थोड़ा सा", "थोड़ी सी", "थोड़े से", "थोड़ा", "थोड़ी", "थोड़े", "ज़रा सा", "जरा सा", "हल्का सा",
        "thoda sa", "thodi si", "thode se", "thoda", "thodi", "thode", "thora", "thori",
        "zara sa", "jara sa", "halka sa", "a little", "little bit",
    ],
    "pinch": ["चुटकी", "chutki", "chutkee", "pinch"],
    "handful": ["मुट्ठी", "mutthi", "muththi", "muthi", "handful"],
    "bowl": ["कटोरी", "katori", "katoree", "bowl"],
    "spoon": ["चम्मच", "chammach", "chamach", "chammuch", "spoon"],
    "glass": ["गिलास", "glass", "gilas"],
    "gesture_reference": ["इतना", "इतनी", "इतने", "itna", "itni", "itne", "this much"],
    "to_taste": [
        "स्वाद अनुसार", "स्वादानुसार", "अंदाज़ से", "अंदाज से", "जितना",
        "swad anusar", "swaad anusaar", "andaaz se", "andaz se", "jitna", "to taste",
    ],
}

_DEVA = "ऀ-ॣ०-ॿ"  # Devanagari letters and marks, excluding । ॥
_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = []
for _kind, _phrases in CUE_PHRASES.items():
    for _p in _phrases:
        _norm = normalize(_p).lower()
        # \b is unreliable for Devanagari combining marks, so use explicit
        # "not a letter/mark" lookarounds. The danda (U+0964/U+0965) is punctuation.
        _PATTERNS.append((_kind, _p, re.compile(rf"(?<![\w{_DEVA}]){re.escape(_norm)}(?![\w{_DEVA}])")))
_PATTERNS.sort(key=lambda t: len(t[1]), reverse=True)


def _word_time(seg: Segment, char_index: int) -> float:
    """Map a character offset in seg.text to the start time of the word there."""
    pos = 0
    lowered = seg.text.lower()
    for word in seg.words:
        idx = lowered.find(word.text.lower(), pos)
        if idx == -1:
            continue
        end = idx + len(word.text)
        if char_index < end:
            return word.start
        pos = end
    return seg.start


def detect_cues(segments: list[Segment], window: float = WINDOW_SECONDS) -> list[Cue]:
    cues: list[Cue] = []
    for seg in segments:
        text = normalize(seg.text).lower()
        taken: list[tuple[int, int]] = []
        for kind, phrase, pattern in _PATTERNS:
            for m in pattern.finditer(text):
                if any(m.start() < e and s < m.end() for s, e in taken):
                    continue  # overlaps a longer phrase already matched
                taken.append((m.start(), m.end()))
                t = _word_time(seg, m.start())
                cues.append(
                    Cue(
                        id=0,
                        segment_id=seg.id,
                        phrase=seg.text[m.start():m.end()],
                        kind=kind,
                        time=t,
                        window=(max(0.0, t - window), t + window),
                        context=seg.text,
                    )
                )
    cues.sort(key=lambda c: c.time)
    for i, c in enumerate(cues):
        c.id = i
    return cues
