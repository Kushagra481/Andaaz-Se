"""The fixed pipeline: transcript -> segments -> cues -> (vision) -> recipe -> review gate.

Each step writes JSON to the work dir, matching the S3 layout in docs/DESIGN.md.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from .cues import detect_cues
from .models import Cue, Recipe, Transcript
from .recipe import RecipeWriter, apply_review_gate, build_prompt, needs_review, to_markdown
from .transcript import load_transcript

log = logging.getLogger(__name__)


@dataclass
class Result:
    transcript: Transcript
    cues: list[Cue]
    recipe: Recipe
    needs_review: bool
    out_dir: Path


def _dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def run(
    transcript_path: str | Path,
    out_dir: str | Path,
    writer: RecipeWriter,
    video_path: str | Path | None = None,
    vision=None,
    video_id: str | None = None,
) -> Result:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    transcript = load_transcript(transcript_path, video_id=video_id)
    _dump(out / "segments.json", transcript.model_dump(mode="json"))
    log.info("%d segments", len(transcript.segments))

    cues = detect_cues(transcript.segments)
    if video_path and vision is not None:
        from .vision import ffmpeg_available, resolve_cues

        if ffmpeg_available():
            cues = resolve_cues(cues, video_path, out, vision)
        else:
            log.warning("ffmpeg not found; skipping visual quantity estimates")
    _dump(out / "cues.json", {"cues": [c.model_dump(mode="json") for c in cues]})
    log.info("%d quantity cues", len(cues))

    recipe = writer.write(build_prompt(transcript, cues))
    recipe = apply_review_gate(recipe, cues)
    flagged = needs_review(recipe)

    _dump(out / "recipe.json", recipe.model_dump(mode="json"))
    (out / "recipe.md").write_text(to_markdown(recipe), encoding="utf-8")
    if flagged:
        from .review import new_review

        _dump(out / "review.json", new_review(transcript.video_id, recipe))
    return Result(transcript, cues, recipe, flagged, out)
