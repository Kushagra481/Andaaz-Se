# Andaaz Se

Turns a video of an elder cooking into a beginner-friendly recipe. Keeps the cook's own words
for amounts ("थोड़ा सा", "ek mutthi"), adds a plain estimate, and flags anything uncertain for review.

Design: [docs/DESIGN.md](docs/DESIGN.md) (architecture) · [docs/VISUAL_DESIGN.md](docs/VISUAL_DESIGN.md) (how the review page looks)

## What works now (milestone 1)

- Parse Amazon Transcribe JSON (Hindi/Hinglish, Devanagari or romanized) into utterance segments
- Detect vague-quantity phrases with rules (thoda sa, chutki, mutthi, katori, chammach, itna, andaaz se, …)
- Optional: grab frames around each phrase with ffmpeg (bundled via `imageio-ffmpeg`) and ask a free
  vision model to estimate the amount (local Ollama, or Groq in the cloud)
- Write the recipe with a **Strands agent on a free LLM** (local Ollama by default)
- Review gate: precise amounts ("एक किलो") are locked in and never sent for review; vague or
  low-confidence ones are flagged
- Review page: a family member opens one link on a phone or laptop, sees each flagged amount next to
  her exact words, the video frames and the moment in the video, and confirms or corrects it.
  Each choice saves at once and rewrites `recipe.json` / `recipe.md`
- CLI to run Amazon Transcribe on a video (upload to S3, multi-language hi-IN + en-IN)

- AWS deployment: S3 upload → EventBridge → Step Functions → Lambdas → recipe + SNS review alert.
  See [infra/README.md](infra/README.md).

Not built yet: evaluation script.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
ollama pull qwen2.5:7b          # or use the qwen2.5-coder:7b you already have
```

## Run

```powershell
# Sample (synthetic) transcript -> recipe, fully local and free
.venv\Scripts\python -m andaaz run --transcript samples/dadi_halwa_transcript.json --out out/dadi_halwa
```

Outputs in `out/dadi_halwa/`: `segments.json`, `cues.json`, `recipe.json`, `recipe.md`, and `review.json`
when something needs checking.

With a real video:

```powershell
# 1. Transcribe (needs AWS credentials and an S3 bucket; 60 free minutes/month in the first year)
.venv\Scripts\python -m andaaz transcribe --video dadi.mp4 --bucket YOUR-BUCKET --out out/dadi.json
# 2. Recipe, with visual estimates (ollama pull qwen2.5vl:7b, or set ANDAAZ_VISION_PROVIDER=groq)
.venv\Scripts\python -m andaaz run --transcript out/dadi.json --video dadi.mp4 --vision --out out/dadi
```

## Check the flagged amounts

```powershell
.venv\Scripts\python -m andaaz review out/dadi --video dadi.mp4
```

Opens `http://127.0.0.1:8765/#v=dadi` in your browser. The server listens on this computer only.
`--video` is optional (it adds a "Play this moment" button); `--port` and `--no-browser` are also available.
In the cloud the same page is served by a Lambda function URL; the review email carries a private link
(see [infra/README.md](infra/README.md)).

## Choosing the free LLM

| Setting | Effect |
|---|---|
| (nothing) | Local Ollama, `qwen2.5-coder:7b` |
| `ANDAAZ_LLM_MODEL=qwen2.5:7b` | Another local model (general models handle Hindi better than coder models) |
| `ANDAAZ_LLM_PROVIDER=groq` + `ANDAAZ_LLM_API_KEY=...` | Groq free tier, `llama-3.3-70b-versatile` |
| `ANDAAZ_LLM_PROVIDER=gemini` + `ANDAAZ_LLM_API_KEY=...` | Gemini free tier (set `ANDAAZ_LLM_MODEL` to a current model id) |
| `ANDAAZ_LLM_PROVIDER=openai` + `ANDAAZ_LLM_BASE_URL` + `ANDAAZ_LLM_MODEL` | Any OpenAI-compatible endpoint |
| `ANDAAZ_VISION_PROVIDER=ollama\|groq\|gemini\|openai` | Vision model for `--vision` (default `ollama`, `qwen2.5vl:7b`; Groq uses `qwen/qwen3.8-27b` and the same API key) |
| `ANDAAZ_VISION_MODEL`, `ANDAAZ_VISION_BASE_URL`, `ANDAAZ_VISION_API_KEY` | Override the vision model, endpoint or key |

Cloud free tiers may keep or train on what you send. Use local Ollama for private family videos.

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

Tests use a fake LLM and need no network or AWS.
