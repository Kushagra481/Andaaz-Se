"""Estimate vague quantities by showing video frames to a free vision model.

Frames: ffmpeg (system ffmpeg, or the static binary shipped in the `imageio-ffmpeg` wheel,
which is how Lambda gets it). The video can be a local path or an HTTPS (presigned S3) URL.

Models (ANDAAZ_VISION_PROVIDER):
  ollama (default locally)  local, e.g. `ollama pull qwen2.5vl:7b`
  groq   (default in cloud) free tier, OpenAI-compatible, qwen/qwen3.8-27b, max 3 images
  gemini / openai           any OpenAI-compatible endpoint with image input
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol

from .models import Cue

log = logging.getLogger(__name__)

FRAMES_PER_CUE = 3  # Groq's vision model accepts at most 3 images per request

VISION_PROMPT = """These frames are from a cooking video, taken around the moment the cook said:
"{context}"
The vague amount was "{phrase}" (type: {kind}).

Look at the hands, spoon, bowl or pan and estimate the amount in beginner-friendly units
(tsp, tbsp, cup, grams, pinch). Reply with JSON only:
{{"estimate": "e.g. 1-2 tbsp", "confidence": 0.0-1.0, "observation": "what you saw, one sentence"}}
Use low confidence if the amount is not visible."""

VISION_PRESETS = {
    "groq": ("https://api.groq.com/openai/v1", "qwen/qwen3.8-27b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.0-flash"),
}


def ffmpeg_exe() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None
    return _ensure_executable(exe)


def _ensure_executable(exe: str) -> str:
    """Zips built on Windows lose the Unix exec bit and /var/task is read-only on Lambda,
    so copy the binary to /tmp and chmod it there."""
    if os.name != "posix" or os.access(exe, os.X_OK):
        return exe
    tmp = Path("/tmp/andaaz-ffmpeg")
    if not tmp.exists():
        shutil.copyfile(exe, tmp)
        tmp.chmod(0o755)
    return str(tmp)


def ffmpeg_available() -> bool:
    return ffmpeg_exe() is not None


def extract_frames(video: str | Path, cue: Cue, out_dir: str | Path, count: int = FRAMES_PER_CUE) -> list[Path]:
    exe = ffmpeg_exe()
    if exe is None:
        raise RuntimeError("ffmpeg not found (install ffmpeg or `pip install imageio-ffmpeg`)")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lo, hi = cue.window
    step = (hi - lo) / max(count - 1, 1)
    paths = []
    for i in range(count):
        t = lo + i * step
        path = out_dir / f"cue{cue.id:03d}_{i}.jpg"
        # -ss before -i seeks by keyframe index: fast, and over HTTPS it uses range requests
        # instead of downloading the whole video.
        cmd = [exe, "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
               "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(path)]
        subprocess.run(cmd, check=True, timeout=60)
        if path.exists() and path.stat().st_size > 0:
            paths.append(path)
    return paths


def parse_estimate(cue: Cue, content: str) -> Cue:
    start, end = content.find("{"), content.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"vision model returned no JSON: {content[:200]!r}")
    data = json.loads(content[start:end + 1])
    try:
        conf = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        conf = 0.0
    return cue.model_copy(update={
        "estimate": str(data.get("estimate") or "").strip() or None,
        "confidence": max(0.0, min(1.0, conf)),
        "observation": data.get("observation"),
        "source": "vision",
    })


def _prompt(cue: Cue) -> str:
    return VISION_PROMPT.format(context=cue.context, phrase=cue.phrase, kind=cue.kind)


def _post_json(url: str, body: dict, headers: dict, timeout: float, retries: int = 3) -> dict:
    """POST with backoff on 429/5xx (free tiers are rate-limited)."""
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503) or attempt == retries:
                detail = exc.read().decode(errors="replace")[:300]
                raise RuntimeError(f"vision API HTTP {exc.code}: {detail}") from exc
            wait = float(exc.headers.get("Retry-After") or 2 ** (attempt + 1))
            log.info("vision API %s, retrying in %.0fs", exc.code, wait)
            time.sleep(min(wait, 30))
    raise AssertionError("unreachable")


class VisionModel(Protocol):
    def estimate(self, cue: Cue, frames: list[Path]) -> Cue: ...


class OllamaVision:
    def __init__(self, model: str | None = None, host: str | None = None, timeout: float = 180):
        self.model = model or os.getenv("ANDAAZ_VISION_MODEL") or "qwen2.5vl:7b"
        self.host = (host or os.getenv("ANDAAZ_VISION_BASE_URL") or "http://localhost:11434").rstrip("/")
        self.timeout = timeout

    def estimate(self, cue: Cue, frames: list[Path]) -> Cue:
        body = {
            "model": self.model, "stream": False, "format": "json",
            "messages": [{"role": "user", "content": _prompt(cue),
                          "images": [base64.b64encode(p.read_bytes()).decode() for p in frames]}],
        }
        resp = _post_json(f"{self.host}/api/chat", body, {}, self.timeout)
        return parse_estimate(cue, resp["message"]["content"])


class OpenAICompatVision:
    """Groq / Gemini / any OpenAI-compatible chat endpoint with image input."""

    def __init__(self, model: str, base_url: str, api_key: str, timeout: float = 60, json_mode: bool = True):
        self.model, self.base_url, self.api_key = model, base_url.rstrip("/"), api_key
        self.timeout, self.json_mode = timeout, json_mode

    def request_body(self, cue: Cue, frames: list[Path]) -> dict:
        content: list[dict] = [{"type": "text", "text": _prompt(cue)}]
        for p in frames[:FRAMES_PER_CUE]:
            b64 = base64.b64encode(p.read_bytes()).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        body = {"model": self.model, "temperature": 0.2, "max_tokens": 300,
                "messages": [{"role": "user", "content": content}]}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    def estimate(self, cue: Cue, frames: list[Path]) -> Cue:
        resp = _post_json(f"{self.base_url}/chat/completions", self.request_body(cue, frames),
                          {"Authorization": f"Bearer {self.api_key}"}, self.timeout)
        return parse_estimate(cue, resp["choices"][0]["message"]["content"])


def build_vision_from_env() -> VisionModel:
    env = lambda name, default="": os.getenv(name) or default  # noqa: E731
    provider = env("ANDAAZ_VISION_PROVIDER", "ollama").lower()
    if provider == "ollama":
        return OllamaVision()
    base, model = VISION_PRESETS.get(provider, ("", ""))
    base, model = env("ANDAAZ_VISION_BASE_URL", base), env("ANDAAZ_VISION_MODEL", model)
    if not base or not model:
        raise ValueError(f"vision provider {provider!r} needs ANDAAZ_VISION_BASE_URL and ANDAAZ_VISION_MODEL")
    # Reuse the text LLM key when the provider is the same (one free key for both)
    key = env("ANDAAZ_VISION_API_KEY") or env("ANDAAZ_LLM_API_KEY")
    return OpenAICompatVision(model=model, base_url=base, api_key=key)


def resolve_cues(cues: list[Cue], video: str | Path, work_dir: str | Path, vision: VisionModel,
                 max_cues: int = 25, on_frames=None) -> list[Cue]:
    """Best effort: a cue that fails keeps source='none' and is flagged by the review gate.

    on_frames(cue, frames) is called after extraction (the cloud handler uses it to save frames to S3).
    """
    resolved = []
    for i, cue in enumerate(cues):
        if i >= max_cues:
            log.warning("skipping visual check for %d cues beyond max_cues=%d", len(cues) - max_cues, max_cues)
            resolved.extend(cues[i:])
            break
        try:
            frames = extract_frames(video, cue, Path(work_dir) / "frames")
            if on_frames and frames:
                on_frames(cue, frames)
            resolved.append(vision.estimate(cue, frames) if frames else cue)
        except Exception as exc:
            log.warning("vision estimate failed for cue %d (%s): %s", cue.id, cue.phrase, exc)
            resolved.append(cue)
    return resolved
