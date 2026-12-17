# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

delegated: static HTML/CSS + vanilla JS, no build step. One page served two ways: by a tiny local Python server (`python -m andaaz review`) and by an AWS Lambda function URL. Chosen because the rest of the project is Python with no frontend toolchain.

## Users

- **Primary (review page):** a family member of the cook, sometimes the cook herself with help, checking a recipe that was generated from her cooking video. Often on a phone, opened from a review email; sometimes on a laptop after running the pipeline locally. Not technical; may be older.
- **Secondary:** the developer/operator running the pipeline, who reviews locally on a laptop.

## Product Purpose

Andaaz Se turns a video of an elder cooking (first case: dadi making Gajar ka Halwa) into a beginner-friendly written recipe. It keeps her own words for amounts ("थोड़ा सा", "एक कटोरी"), adds a plain estimate, and flags anything it is unsure of. The review page lets a person who knows the cook confirm or correct only the flagged amounts, so the final recipe is trustworthy. Success: every flagged amount is confirmed or corrected in a few minutes, from a phone, without instructions.

## Positioning

The recipe preserves the cook's own measures alongside estimates, and every uncertain amount is tied to the exact moment in her video (frames, transcript line, timestamp) so the reviewer judges from evidence, not memory.

## Operating Context

- Pipeline: Amazon Transcribe (Hindi + Indian English) → rule-based detection of vague amounts → free vision model estimates from video frames → Strands agent on a free LLM writes the recipe → review gate flags items.
- Review data per video: `recipe.json` (ingredients with `quantity_raw`, `quantity_estimate`, `confidence`, `needs_review`, `evidence` timestamps; steps; `review_notes`), `cues.json` (phrase, time window, vision estimate, observation), `segments.json` (timestamped transcript lines), frames (3 JPEGs per cue), the video itself.
- Locally files live in `out/<video_id>/`; in the cloud in S3 under `recipes/`, `reviews/`, `work/<id>/`.

## Capabilities and Constraints

- Reviewer can change **only flagged amounts**: confirm the estimate, or correct it, optionally with a note. Everything else is read-only.
- Interface language is English; the cook's words are always shown exactly as said, in Devanagari.
- Must work on phone and laptop. No login: the cloud link carries an unguessable per-review token.
- Saving writes the corrected recipe back (JSON + Markdown) and closes the review when nothing is left flagged.
- Undecided: multi-reviewer conflict handling (last write wins for now).

## Brand Commitments

- Name: "Andaaz Se" (Hindi: "by estimate / by feel").
- Voice: warm, plain, respectful of the cook; never makes her measures sound wrong.

## Evidence on Hand

- `samples/dadi_halwa_transcript.json`: synthetic Transcribe-style transcript (not a real recording).
- `out/dadi_halwa/`: one real local run of the pipeline on that synthetic transcript (recipe, cues, segments).
- No real cooking video or frames yet; any demo frames must be labelled synthetic.

## Product Principles

1. Her words first: the cook's own measure is the primary fact, the estimate is the helper.
2. Evidence beside every question: never ask the reviewer to judge without the frame, the line, or the moment.
3. Only ask what matters: show what is flagged, keep everything else out of the way.
4. Finish in one sitting on a phone.

## Accessibility & Inclusion

- Older and non-technical reviewers: large touch targets, high contrast, plain words, no hidden gestures.
- Devanagari must render correctly at readable sizes.
