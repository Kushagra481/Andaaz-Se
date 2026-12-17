"""Parse Amazon Transcribe JSON output into utterance-level segments."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from .models import Segment, Transcript, Word

SENTENCE_END = {".", "?", "!", "।", "॥"}
PAUSE_SECONDS = 0.8


def normalize(text: str) -> str:
    """NFC-normalize so Devanagari nukta forms (ड़ vs ड + ़) compare equal."""
    return unicodedata.normalize("NFC", text)


def parse_words(transcribe_json: dict) -> tuple[list[Word | str], str]:
    """Return word items (Word) interleaved with punctuation marks (str), plus the main language."""
    results = transcribe_json["results"]
    items: list[Word | str] = []
    for item in results.get("items", []):
        alt = item["alternatives"][0]
        content = normalize(alt["content"])
        if item.get("type") == "punctuation":
            items.append(content)
            continue
        items.append(
            Word(
                text=content,
                start=float(item["start_time"]),
                end=float(item["end_time"]),
                confidence=float(alt.get("confidence") or 0.0),
                language=item.get("language_code"),
            )
        )
    language = transcribe_json.get("results", {}).get("language_code") or "hi-IN"
    return items, language


def segment(items: list[Word | str], pause: float = PAUSE_SECONDS) -> list[Segment]:
    segments: list[Segment] = []
    current: list[Word] = []
    text_parts: list[str] = []

    def flush() -> None:
        if not current:
            return
        conf = sum(w.confidence for w in current) / len(current)
        segments.append(
            Segment(
                id=len(segments),
                start=current[0].start,
                end=current[-1].end,
                text=" ".join(text_parts).strip(),
                confidence=round(conf, 3),
                words=list(current),
            )
        )
        current.clear()
        text_parts.clear()

    for item in items:
        if isinstance(item, str):
            if text_parts:
                text_parts[-1] += item
            if item in SENTENCE_END:
                flush()
            continue
        if current and item.start - current[-1].end > pause:
            flush()
        current.append(item)
        text_parts.append(item.text)
    flush()
    return segments


def load_transcript(path: str | Path, video_id: str | None = None) -> Transcript:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items, language = parse_words(data)
    vid = video_id or data.get("jobName") or Path(path).stem
    return Transcript(video_id=vid, language=language, segments=segment(items))
