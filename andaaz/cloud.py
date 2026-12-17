"""Lambda handlers for the Step Functions pipeline (infra/template.yaml).

S3 layout (one bucket):
  raw-videos/{video_id}.mp4  -> upload here to start
  transcripts/{video_id}.json   written by Amazon Transcribe
  work/{video_id}/segments.json, cues.json
  recipes/{video_id}.json, .md
  reviews/{video_id}.json       only when something needs a human
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import PurePosixPath

from .aws import start_transcription
from .cues import detect_cues
from .models import Cue, Transcript
from .recipe import apply_review_gate, build_prompt, needs_review, to_markdown
from .transcript import parse_words, segment

log = logging.getLogger()
log.setLevel(logging.INFO)

_s3 = None


def _client():
    global _s3
    if _s3 is None:
        import boto3

        _s3 = boto3.client("s3")
    return _s3


def video_id_from_key(key: str) -> str:
    stem = PurePosixPath(key).stem
    return re.sub(r"[^0-9a-zA-Z._-]", "-", stem) or "video"


def _get_json(bucket: str, key: str, s3=None) -> dict:
    s3 = s3 or _client()
    return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())


def _put(bucket: str, key: str, body: str, content_type: str, s3=None) -> None:
    s3 = s3 or _client()
    s3.put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"), ContentType=content_type,
                  ServerSideEncryption="AES256")


def _put_json(bucket: str, key: str, data, s3=None) -> None:
    _put(bucket, key, json.dumps(data, ensure_ascii=False, indent=2), "application/json", s3)


# ---- step 1: start transcription ------------------------------------------------------

def start_handler(event, context=None, transcribe=None):
    """Input: the EventBridge 'Object Created' event (the state machine's input)."""
    bucket = event["detail"]["bucket"]["name"]
    key = event["detail"]["object"]["key"]
    video_id = video_id_from_key(key)
    job_name = start_transcription(f"s3://{bucket}/{key}", bucket, video_id, transcribe=transcribe)
    log.info("started %s for s3://%s/%s", job_name, bucket, key)
    return {"bucket": bucket, "key": key, "video_id": video_id, "job_name": job_name}


# ---- step 2: transcript -> segments + cues ----------------------------------------------

def analyze_handler(event, context=None, s3=None):
    bucket, video_id = event["bucket"], event["video_id"]
    raw = _get_json(bucket, f"transcripts/{video_id}.json", s3)
    items, language = parse_words(raw)
    segments = segment(items)
    if not segments:
        raise ValueError(f"transcript for {video_id} has no speech")
    transcript = Transcript(video_id=video_id, language=language, segments=segments)
    cues = detect_cues(segments)
    _put_json(bucket, f"work/{video_id}/segments.json", transcript.model_dump(mode="json"), s3)
    _put_json(bucket, f"work/{video_id}/cues.json", {"cues": [c.model_dump(mode="json") for c in cues]}, s3)
    return {**event, "segments": len(segments), "cues": len(cues)}


# ---- step 3: visual estimates for vague amounts ------------------------------------------------

def vision_handler(event, context=None, s3=None, vision=None):
    """Grab frames around each cue straight from S3 (presigned URL, ffmpeg range reads; falls
    back to downloading to /tmp) and ask a free vision model. Best effort: failures leave
    cues unverified and the review gate flags them."""
    import tempfile

    from .vision import build_vision_from_env, resolve_cues

    bucket, video_id, key = event["bucket"], event["video_id"], event["key"]
    s3 = s3 or _client()
    cues = [Cue(**c) for c in _get_json(bucket, f"work/{video_id}/cues.json", s3)["cues"]]
    if not cues or (vision is None and (os.getenv("ANDAAZ_VISION_PROVIDER") or "").lower() == "none"):
        return {**event, "vision": {"checked": 0, "estimated": 0}}

    if vision is None:
        _load_llm_key()
        vision = build_vision_from_env()

    frames_seen = [0]

    def save_frames(cue, frames):
        frames_seen[0] += len(frames)
        for f in frames:
            s3.put_object(Bucket=bucket, Key=f"work/{video_id}/frames/{f.name}", Body=f.read_bytes(),
                          ContentType="image/jpeg", ServerSideEncryption="AES256")

    max_cues = int(os.getenv("ANDAAZ_VISION_MAX_CUES") or 25)
    with tempfile.TemporaryDirectory() as tmp:
        video = s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=900)
        resolved = resolve_cues(cues, video, tmp, vision, max_cues=max_cues, on_frames=save_frames)
        if frames_seen[0] == 0:
            # ffmpeg couldn't read the HTTPS URL (some builds lack TLS); retry once from a local copy
            log.info("no frames via URL; downloading video to /tmp")
            local = os.path.join(tmp, "video" + PurePosixPath(key).suffix)
            s3.download_file(bucket, key, local)
            resolved = resolve_cues(cues, local, tmp, vision, max_cues=max_cues, on_frames=save_frames)

    _put_json(bucket, f"work/{video_id}/cues.json", {"cues": [c.model_dump(mode="json") for c in resolved]}, s3)
    estimated = sum(1 for c in resolved if c.source == "vision")
    log.info("vision: %d/%d cues estimated", estimated, len(resolved))
    return {**event, "vision": {"checked": len(resolved), "estimated": estimated}}


# ---- step 4: recipe with a free LLM ---------------------------------------------------------

def _load_llm_key() -> None:
    """Read the free-tier API key from SSM Parameter Store (free) once per cold start."""
    if os.getenv("ANDAAZ_LLM_API_KEY") or not os.getenv("ANDAAZ_LLM_API_KEY_PARAM"):
        return
    import boto3

    resp = boto3.client("ssm").get_parameter(Name=os.environ["ANDAAZ_LLM_API_KEY_PARAM"], WithDecryption=True)
    os.environ["ANDAAZ_LLM_API_KEY"] = resp["Parameter"]["Value"]


def recipe_handler(event, context=None, s3=None, writer=None):
    bucket, video_id = event["bucket"], event["video_id"]
    transcript = Transcript.model_validate(_get_json(bucket, f"work/{video_id}/segments.json", s3))
    cues = [Cue(**c) for c in _get_json(bucket, f"work/{video_id}/cues.json", s3)["cues"]]

    if writer is None:
        _load_llm_key()
        from .recipe import StrandsRecipeWriter

        writer = StrandsRecipeWriter()
    recipe = apply_review_gate(writer.write(build_prompt(transcript, cues)), cues)
    flagged = needs_review(recipe)

    _put_json(bucket, f"recipes/{video_id}.json", recipe.model_dump(mode="json"), s3)
    _put(bucket, f"recipes/{video_id}.md", to_markdown(recipe), "text/markdown; charset=utf-8", s3)
    review_link = ""
    if flagged:
        from .review import new_review

        review = new_review(video_id, recipe, video_key=event.get("key"))
        _put_json(bucket, f"reviews/{video_id}.json", review, s3)
        base = (os.getenv("REVIEW_URL") or "").rstrip("/")
        # Token rides in the #fragment: browsers never send it in the GET, so it stays out of logs.
        review_link = f"{base}/#v={video_id}&t={review['token']}" if base else ""
    return {
        **event,
        "title": recipe.title,
        "needs_review": flagged,
        "review_notes": recipe.review_notes,
        "recipe_key": f"recipes/{video_id}.md",
        "review_link": review_link,
    }


# ---- review page (Lambda function URL) ---------------------------------------------------------

def _http(status: int, body, ctype: str = "application/json; charset=utf-8") -> dict:
    from .review import PAGE_CSP

    if not isinstance(body, str):
        body = json.dumps(body, ensure_ascii=False)
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": ctype,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": PAGE_CSP,
        },
        "body": body,
    }


def review_handler(event, context=None, s3=None):
    """Lambda function URL (payload v2). Same API as the local review server, guarded by the
    per-review token from reviews/<id>.json, sent by the page in the X-Review-Token header."""
    import base64

    from .review import ReviewError, S3Store, apply_decisions, build_view, check_token, ui_html

    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    try:
        if method == "GET" and path in ("/", "/index.html"):
            return _http(200, ui_html(), "text/html; charset=utf-8")
        if path != "/api/review" or method not in ("GET", "POST"):
            raise ReviewError(404, "Not found.")
        video_id = (event.get("queryStringParameters") or {}).get("video", "")
        if not re.fullmatch(r"[0-9a-zA-Z._-]{1,200}", video_id):
            raise ReviewError(404, "This review was not found.")
        store = S3Store(os.environ["BUCKET"], s3 or _client())
        _recipe, _cues, _segs, review = store.load(video_id)
        check_token(review, (event.get("headers") or {}).get("x-review-token"))
        if method == "GET":
            return _http(200, build_view(store, video_id))
        body = event.get("body") or ""
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode("utf-8")
        if len(body) > 64 * 1024:
            raise ReviewError(400, "Request body too large.")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ReviewError(400, "Request body is not JSON.") from exc
        return _http(200, apply_decisions(store, video_id, payload))
    except ReviewError as exc:
        return _http(exc.status, {"error": exc.message})
