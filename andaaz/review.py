"""Review backend shared by the local server and the cloud Lambda function URL.

A reviewer can change only the amounts that were flagged: confirm the estimate, or
correct it, optionally with a note. Everything else is read-only.

API (same locally and in the cloud):
  GET  /api/review?video=<id>    -> view (see build_view)
  POST /api/review?video=<id>    body {"decisions": [{"index": 0, "action": "confirm"|"change",
                                                       "quantity": "...", "note": "..."}]}
"""

from __future__ import annotations

import hmac
import json
import secrets
import time
from pathlib import Path
from typing import Protocol

from .models import Cue, Recipe, Segment
from .recipe import _matches_cue, needs_review, to_markdown

MAX_QUANTITY = 80
MAX_NOTE = 300
TOKEN_TTL_SECONDS = 30 * 24 * 3600


class ReviewError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class Store(Protocol):
    def load(self, video_id: str) -> tuple[Recipe, list[Cue], list[Segment], dict]: ...
    def frame_urls(self, video_id: str, cue_id: int) -> list[str]: ...
    def video_url(self, video_id: str, review: dict) -> str | None: ...
    def save(self, video_id: str, recipe: Recipe, review: dict) -> None: ...


def new_review(video_id: str, recipe: Recipe, video_key: str | None = None) -> dict:
    return {
        "video_id": video_id,
        "status": "open" if needs_review(recipe) else "resolved",
        "notes": recipe.review_notes,
        "video_key": video_key,
        "token": secrets.token_urlsafe(24),
        "created_at": int(time.time()),
    }


def check_token(review: dict, token: str | None, now: float | None = None) -> None:
    expected = review.get("token") or ""
    if not token or not expected or not hmac.compare_digest(token, expected):
        raise ReviewError(403, "This review link is not valid.")
    if (now or time.time()) - review.get("created_at", 0) > TOKEN_TTL_SECONDS:
        raise ReviewError(403, "This review link has expired.")


def is_review_item(ing) -> bool:
    return ing.needs_review or ing.reviewed


def _lines_for(times: list[float], window: tuple[float, float] | None, segments: list[Segment]) -> list[dict]:
    hits = []
    for s in segments:
        in_window = window is not None and s.start <= window[1] and s.end >= window[0]
        if in_window or any(s.start - 0.5 <= t <= s.end + 0.5 for t in times):
            hits.append({"start": s.start, "end": s.end, "text": s.text})
    return hits[:2]


def build_view(store: Store, video_id: str) -> dict:
    recipe, cues, segments, review = store.load(video_id)
    items, confirmed = [], []
    for idx, ing in enumerate(recipe.ingredients):
        if not is_review_item(ing):
            confirmed.append({"index": idx, "name": ing.name, "quantity_raw": ing.quantity_raw,
                              "quantity_estimate": ing.quantity_estimate,
                              "time": ing.evidence[0] if ing.evidence else None})
            continue
        cue = next((c for c in cues if _matches_cue(ing, c)), None)
        times = list(ing.evidence) or ([cue.time] if cue else [])
        items.append({
            "index": idx,
            "name": ing.name,
            "quantity_raw": ing.quantity_raw,
            "quantity_estimate": ing.quantity_estimate,
            "confidence": ing.confidence,
            "status": "checked" if ing.reviewed else "waiting",
            "original_estimate": ing.original_estimate,
            "changed": bool(ing.original_estimate) and ing.original_estimate != ing.quantity_estimate,
            "reviewer_note": ing.reviewer_note,
            "time": times[0] if times else None,
            "seen": (cue.observation if cue and cue.source == "vision" else None),
            "seen_estimate": (cue.estimate if cue and cue.source == "vision" else None),
            "frames": store.frame_urls(video_id, cue.id) if cue else [],
            "lines": _lines_for(times, cue.window if cue else None, segments),
        })
    return {
        "video_id": video_id,
        "title": recipe.title,
        "status": "open" if needs_review(recipe) else "resolved",
        "video_url": store.video_url(video_id, review),
        "duration": max((s.end for s in segments), default=None),
        "items": items,
        "confirmed": confirmed,
        "waiting": sum(1 for i in items if i["status"] == "waiting"),
    }


def apply_decisions(store: Store, video_id: str, payload: dict) -> dict:
    decisions = payload.get("decisions") if isinstance(payload, dict) else None
    if not isinstance(decisions, list) or not decisions:
        raise ReviewError(400, "Nothing to save.")
    recipe, _cues, _segments, review = store.load(video_id)

    for d in decisions:
        if not isinstance(d, dict):
            raise ReviewError(400, "Each decision must be an object.")
        idx = d.get("index")
        if not isinstance(idx, int) or not 0 <= idx < len(recipe.ingredients):
            raise ReviewError(400, f"Unknown item {idx!r}.")
        ing = recipe.ingredients[idx]
        if not is_review_item(ing):
            raise ReviewError(400, f"{ing.name} was not flagged, so it cannot be changed here.")
        note = str(d.get("note") or "").strip()
        if len(note) > MAX_NOTE:
            raise ReviewError(400, f"Note for {ing.name} is too long (max {MAX_NOTE} characters).")
        action = d.get("action")
        if action == "confirm":
            ing.confidence = max(ing.confidence, 0.9)
        elif action == "change":
            qty = str(d.get("quantity") or "").strip()
            if not qty:
                raise ReviewError(400, f"Write the amount for {ing.name}.")
            if len(qty) > MAX_QUANTITY:
                raise ReviewError(400, f"Amount for {ing.name} is too long (max {MAX_QUANTITY} characters).")
            if not ing.original_estimate:
                ing.original_estimate = ing.quantity_estimate
            ing.quantity_estimate = qty
            ing.confidence = 1.0
        else:
            raise ReviewError(400, f"Unknown action {action!r}.")
        ing.needs_review = False
        ing.reviewed = True
        ing.reviewer_note = note

    reviewed_names = {i.name for i in recipe.ingredients if i.reviewed}
    recipe.review_notes = [n for n in recipe.review_notes if n.split(":", 1)[0] not in reviewed_names]
    review = {**review, "notes": recipe.review_notes,
              "status": "open" if needs_review(recipe) else "resolved",
              "updated_at": int(time.time())}
    store.save(video_id, recipe, review)
    return build_view(store, video_id)


# ---- local files: out/<video_id>/ ---------------------------------------------------------

class LocalStore:
    def __init__(self, out_dir: str | Path, video_path: str | Path | None = None):
        self.dir = Path(out_dir)
        self.video_path = Path(video_path) if video_path else None

    @property
    def video_id(self) -> str:
        return self.dir.name

    def _json(self, name: str, default=None):
        p = self.dir / name
        if not p.exists():
            if default is not None:
                return default
            raise ReviewError(404, f"{p} not found. Run the pipeline first.")
        return json.loads(p.read_text(encoding="utf-8"))

    def load(self, video_id: str):
        recipe = Recipe.model_validate(self._json("recipe.json"))
        cues = [Cue(**c) for c in self._json("cues.json", {"cues": []})["cues"]]
        segments = [Segment(**s) for s in self._json("segments.json", {"segments": []})["segments"]]
        review = self._json("review.json", {})
        return recipe, cues, segments, review

    def frame_urls(self, video_id: str, cue_id: int) -> list[str]:
        frames = sorted((self.dir / "frames").glob(f"cue{cue_id:03d}_*.jpg"))
        return [f"/files/frames/{f.name}" for f in frames]

    def video_url(self, video_id: str, review: dict) -> str | None:
        return "/files/video" if self.video_path and self.video_path.exists() else None

    def save(self, video_id: str, recipe: Recipe, review: dict) -> None:
        (self.dir / "recipe.json").write_text(json.dumps(recipe.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")
        (self.dir / "recipe.md").write_text(to_markdown(recipe), encoding="utf-8")
        (self.dir / "review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")


# ---- S3: recipes/, reviews/, work/<id>/ -------------------------------------------------------

class S3Store:
    def __init__(self, bucket: str, s3, url_ttl: int = 3600):
        self.bucket, self.s3, self.url_ttl = bucket, s3, url_ttl

    def _json(self, key: str, default=None):
        try:
            return json.loads(self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read())
        except Exception as exc:
            if default is not None and "NoSuchKey" in type(exc).__name__ + str(exc):
                return default
            if default is not None and isinstance(exc, KeyError):
                return default
            raise ReviewError(404, "This review was not found.") from exc

    def load(self, video_id: str):
        recipe = Recipe.model_validate(self._json(f"recipes/{video_id}.json"))
        cues = [Cue(**c) for c in self._json(f"work/{video_id}/cues.json", {"cues": []})["cues"]]
        segments = [Segment(**s) for s in self._json(f"work/{video_id}/segments.json", {"segments": []})["segments"]]
        review = self._json(f"reviews/{video_id}.json")
        return recipe, cues, segments, review

    def _url(self, key: str) -> str:
        return self.s3.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key},
                                              ExpiresIn=self.url_ttl)

    def frame_urls(self, video_id: str, cue_id: int) -> list[str]:
        prefix = f"work/{video_id}/frames/cue{cue_id:03d}_"
        resp = self.s3.list_objects_v2(Bucket=self.bucket, Prefix=prefix)
        return [self._url(o["Key"]) for o in sorted(resp.get("Contents", []), key=lambda o: o["Key"])]

    def video_url(self, video_id: str, review: dict) -> str | None:
        key = review.get("video_key")
        return self._url(key) if key else None

    def save(self, video_id: str, recipe: Recipe, review: dict) -> None:
        def put(key, body, ctype):
            self.s3.put_object(Bucket=self.bucket, Key=key, Body=body.encode("utf-8"), ContentType=ctype,
                               ServerSideEncryption="AES256")

        put(f"recipes/{video_id}.json", json.dumps(recipe.model_dump(mode="json"), ensure_ascii=False, indent=2), "application/json")
        put(f"recipes/{video_id}.md", to_markdown(recipe), "text/markdown; charset=utf-8")
        put(f"reviews/{video_id}.json", json.dumps(review, ensure_ascii=False, indent=2), "application/json")


UI_PATH = Path(__file__).with_name("review_ui") / "index.html"


# Same policy locally and in the cloud: inline page script/styles, Google Fonts, frames and video
# from this server or presigned S3 URLs, API calls only to this server, never framed.
PAGE_CSP = ("default-src 'self'; img-src 'self' https: data:; media-src 'self' https:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")


def ui_html() -> str:
    return UI_PATH.read_text(encoding="utf-8")
