"""CLI.

  python -m andaaz run --transcript samples/dadi_halwa_transcript.json --out out/dadi_halwa
  python -m andaaz run --transcript t.json --video dadi.mp4 --vision --out out/x
  python -m andaaz transcribe --video dadi.mp4 --bucket my-andaaz-bucket --out t.json
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path


def cmd_run(args) -> int:
    from .pipeline import run
    from .recipe import StrandsRecipeWriter

    vision = None
    if args.vision:
        from .vision import build_vision_from_env

        vision = build_vision_from_env()
    result = run(args.transcript, args.out, StrandsRecipeWriter(), video_path=args.video, vision=vision)
    print((result.out_dir / "recipe.md").read_text(encoding="utf-8"))
    print(f"\nWrote {result.out_dir}/ (segments, cues, recipe.json, recipe.md)")
    if result.needs_review:
        print(f"Needs review: {len(result.recipe.review_notes)} note(s) in review.json")
    return 0


def cmd_transcribe(args) -> int:
    from . import aws

    video_id = args.video_id or Path(args.video).stem
    if args.video.startswith("s3://"):
        media_uri = args.video
    else:
        media_uri = aws.upload(args.video, args.bucket, f"raw-videos/{Path(args.video).name}")
        print(f"Uploaded to {media_uri}")
    job = aws.start_transcription(media_uri, args.bucket, video_id)
    print(f"Started {job}; waiting...")
    aws.wait_for_transcription(job)
    path = aws.download_transcript(args.bucket, video_id, args.out)
    print(f"Transcript saved to {path}")
    return 0


def cmd_review(args) -> int:
    from .review_server import serve

    serve(args.out_dir, video=args.video, port=args.port, open_browser=not args.no_browser)
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="andaaz", description="Cooking video -> beginner recipe")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="transcript JSON (+ optional video) -> recipe")
    r.add_argument("--transcript", required=True, help="Amazon Transcribe output JSON")
    r.add_argument("--video", help="local video file, for visual quantity estimates")
    r.add_argument("--vision", action="store_true",
                   help="estimate vague amounts from video frames (ANDAAZ_VISION_PROVIDER, default ollama)")
    r.add_argument("--out", required=True, help="output directory")
    r.set_defaults(func=cmd_run)

    t = sub.add_parser("transcribe", help="run Amazon Transcribe on a video")
    t.add_argument("--video", required=True, help="local path or s3:// URI")
    t.add_argument("--bucket", required=True, help="S3 bucket for uploads and transcripts")
    t.add_argument("--video-id")
    t.add_argument("--out", required=True, help="where to save the transcript JSON")
    t.set_defaults(func=cmd_transcribe)

    rv = sub.add_parser("review", help="open the review page for a pipeline output folder")
    rv.add_argument("out_dir", help="folder written by `run`, e.g. out/dadi_halwa")
    rv.add_argument("--video", help="the video file, so the page can play each moment")
    rv.add_argument("--port", type=int, default=8765)
    rv.add_argument("--no-browser", action="store_true")
    rv.set_defaults(func=cmd_review)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
