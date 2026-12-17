# Andaaz Se — Revised Design (v2)

Turn a recording of an elder cooking (first target: dadi making Gajar ka Halwa) into a
beginner-friendly recipe that keeps *her* measures ("thoda sa", "ek mutthi") while
estimating what they mean and saying how sure it is.

This revision replaces the v1 draft. Main changes:

| v1 | v2 | Why |
|---|---|---|
| A Strands agent decides when to call each step | Fixed pipeline (Step Functions in the cloud, plain Python locally); Strands is used only where judgment is needed | The order never changes; an agent loop adds cost, randomness and Lambda timeouts |
| Custom gesture classifier (Rekognition/MediaPipe) | Vision LLM looks at frames around each spoken quantity cue | Rekognition does not classify hand poses; a classifier needs labelled data we don't have |
| Paid LLM (Claude via Bedrock) | Free LLMs: local Ollama by default, free-tier OpenAI-compatible APIs (Groq, Gemini) as an option | Cost |
| Recipe steps are plain strings | Every ingredient and step carries evidence timestamps, confidence and `needs_review` | Drives the human review step and lets the UI jump to the video |
| Word-level alignment rows | Utterance-level segments + quantity cues with a time window | Words are too fine; cues are what matter |
| "thoda sa" → "1/2 cup" | Keep the raw phrase, add an estimate, flag low confidence | No invented precision |

## 1. Goals and users

- **Home cook:** gets ingredients and ordered steps they can follow.
- **Novice:** every vague measure has a plain-language estimate next to dadi's own words.
- **Reviewer (family member):** sees only the uncertain items, each linked to the moment in the video.
- **Operator:** can process many videos without babysitting.

Non-goals for v2: live/streaming captions, multi-speaker kitchens, recipes other than one dish per video.

## 2. Pipeline

As deployed (`infra/template.yaml`, `infra/statemachine.asl.json`):

```mermaid
flowchart TD
    U["Upload video to S3 raw-videos/"] --> EB["EventBridge rule: Object Created, prefix raw-videos/"]
    EB --> S["StartTranscription (Lambda: hi-IN + en-IN job)"]
    S --> W["Wait 30 s"]
    W --> G["getTranscriptionJob (SDK integration)"]
    G --> RDY{"Status?"}
    RDY -->|"IN_PROGRESS"| W
    RDY -->|"FAILED"| FAIL["Fail"]
    RDY -->|"COMPLETED"| A["AnalyzeTranscript (Lambda: segments + cues to work/)"]
    A --> V["EstimateQuantities (Lambda: ffmpeg frames + free vision model)"]
    V -->|"success or caught failure"| R["WriteRecipe (Lambda: Strands + free LLM, review gate, recipes/)"]
    R --> Q{"needs_review?"}
    Q -->|yes| N["SNS publish to reviewer + reviews/ JSON"]
    Q -->|no| D["Succeed"]
    N --> D
```

EstimateQuantities is best effort. ffmpeg comes from the `imageio-ffmpeg` wheel (a static Linux
binary, so no Docker or layer), and it reads frames from a presigned S3 URL using range requests.
If no frame can be read that way, it downloads the video to `/tmp` once. Frames are saved to
`work/{id}/frames/` for the reviewer. The model is Groq's free `qwen/qwen3.8-27b` (max 3 images
per request, JSON mode), sharing the same API key as the text LLM. If the step fails, the
pipeline continues and the review gate flags the unverified amounts.

Locally the same steps run in one process (`python -m andaaz run ...`), so everything can be
developed without AWS. Each step reads and writes plain JSON so it can be a Lambda later.

### Step details

1. **Transcribe.** Batch job on the uploaded MP4 (Transcribe accepts MP4 directly).
   Use multi-language identification with `hi-IN` and `en-IN` for Hinglish. Expect Hindi output
   in Devanagari; downstream code handles both Devanagari and romanized text.
   Do not poll from Lambda. As built, the state machine waits with a 30 s Wait state and calls
   `getTranscriptionJob` through the Step Functions SDK integration: no Lambda time is spent
   waiting and a 15-min video costs ~30 state transitions (free tier: 4,000/month). The whole
   execution times out after 2 h. Locally, the CLI polls, or takes an existing transcript JSON.
   Free tier: 60 minutes/month for the first 12 months; after that about $0.024/min (check region).
2. **Segment.** Group words into utterances, splitting on sentence punctuation or a pause > 0.8 s.
3. **Detect cues.** A rule list of vague-quantity phrases in both scripts (थोड़ा/thoda, चुटकी/chutki,
   मुट्ठी/mutthi, कटोरी/katori, चम्मच/chammach, इतना/itna, ...). Each cue gets a window of ±2 s.
   Rules are cheap, testable and good enough for a known vocabulary; the LLM fixes misses later.
4. **Frames.** ffmpeg grabs 3 frames per cue window.
5. **Vision estimate.** A free vision model (locally Ollama `qwen2.5vl:7b`; in the cloud Groq
   `qwen/qwen3.8-27b`) gets the frames
   plus the utterance and returns `{estimate, unit, confidence, observation}`. If no vision model
   is available, the cue stays with confidence 0 and `needs_review = true`.
6. **Recipe.** A Strands `Agent` with a free model and `structured_output_model=Recipe` turns
   segments + resolved cues into the recipe. Pydantic validates the result.
7. **Review gate.** Anything with confidence < 0.6, a cue without a vision estimate, or an
   ingredient the model could not tie to an utterance is flagged.

## 3. Free LLM options

| Provider | How | Cost | Notes |
|---|---|---|---|
| **Ollama (default)** | `strands.models.ollama.OllamaModel`, `http://localhost:11434` | Free, local | Text: `qwen2.5:7b` / `qwen2.5-coder:7b`. Vision: `qwen2.5vl:7b`. Needs ~8 GB RAM per model. |
| Groq | `OpenAIModel`, base URL `https://api.groq.com/openai/v1` | Free tier, rate-limited | Fast; needs `GROQ_API_KEY`. |
| Gemini | `OpenAIModel`, base URL `https://generativelanguage.googleapis.com/v1beta/openai/` | Free tier, rate-limited | Has vision; free-tier data may be used for training — don't use for private family videos without consent. |

Selected with `ANDAAZ_LLM_PROVIDER=ollama|openai` and `ANDAAZ_LLM_MODEL`, `ANDAAZ_LLM_BASE_URL`,
`ANDAAZ_LLM_API_KEY`. In the cloud, Ollama would run on an EC2/Fargate GPU box — not free, so
for the hackathon demo run the LLM steps locally or on a free API.

## 4. Data contracts

All timestamps are seconds from the start of the video (floats).

```jsonc
// segments.json
{"video_id": "dadi_halwa", "language": "hi-IN",
 "segments": [{"id": 0, "start": 0.5, "end": 3.1, "text": "सबसे पहले गाजर को साफ कर लो", "confidence": 0.94}]}

// cues.json
{"cues": [{"id": 0, "segment_id": 7, "phrase": "थोड़ा सा", "kind": "small_amount",
           "time": 41.2, "window": [39.2, 43.2], "context": "थोड़ा सा घी डालो",
           "estimate": "1-2 tbsp", "confidence": 0.55, "observation": "spoon of ghee, partly full",
           "source": "vision"}]}
```

```jsonc
// recipe.json
{
  "title": "Gajar ka Halwa",
  "servings": "4",
  "ingredients": [
    {"name": "Carrots (gajar)", "quantity_raw": "1 kilo", "quantity_estimate": "1 kg",
     "confidence": 0.9, "needs_review": false, "evidence": [12.4]},
    {"name": "Ghee", "quantity_raw": "थोड़ा सा", "quantity_estimate": "1-2 tbsp",
     "confidence": 0.55, "needs_review": true, "evidence": [41.2]}
  ],
  "steps": [
    {"number": 1, "text": "Wash, peel and grate the carrots.", "start": 0.5, "end": 30.0,
     "tip": "Use the thick side of the grater.", "needs_review": false}
  ],
  "review_notes": ["Ghee amount estimated from video; please confirm."]
}
```

`quantity_raw` is always what dadi said; `quantity_estimate` is our best plain-language guess.

## 5. Storage layout (S3, SSE-S3 encryption, block public access)

```
raw-videos/{video_id}.mp4         deleted after 90 days (lifecycle rule)
transcripts/{video_id}.json       deleted after 90 days
work/{video_id}/segments.json, cues.json, frames/*.jpg   deleted after 30 days
recipes/{video_id}.json, .md      kept
reviews/{video_id}.json           kept until resolved
```

## 6. Privacy

- Written or recorded consent from the person filmed, stored outside the data bucket.
- Face and voice are biometric data: least-privilege IAM, encryption at rest, lifecycle deletion,
  an "erase everything for video X" command.
- Prefer local Ollama for private videos; cloud free tiers may retain or train on inputs.

## 7. Evaluation

Build a small gold set first: 3–5 videos with a hand-written recipe and hand-labelled cues.

| Metric | Target for v2 |
|---|---|
| Ingredient recall / precision vs gold | ≥ 0.9 / ≥ 0.85 |
| Step order: Kendall tau vs gold order | ≥ 0.8 |
| Cue detection recall (labelled vague phrases found) | ≥ 0.9 |
| Quantity estimate within gold range | ≥ 70% of cues; the rest flagged |
| Transcribe WER on the gold set | measured, no target until baseline exists |
| End-to-end time for a 15-min video | < 15 min |

A recipe is **accepted** when ingredient recall ≥ 0.9, no critical step is missing, and every
remaining uncertain item is flagged. Otherwise it goes to review.

## 8. Testing

- Unit: transcript parsing (punctuation items, Devanagari), segmentation, cue rules, review gate.
- Contract: recipe output validates against the Pydantic model; malformed LLM output is retried once.
- Pipeline: end-to-end with a fixture transcript and a fake LLM (no network).
- Manual/integration: one real Transcribe job and one local Ollama run on the sample video.
- Domain check: in the halwa gold recipe, carrots are cooked down in milk before sugar is added;
  the step-order metric must catch a recipe that adds sugar first.

## 9. Cost (hackathon scale, ~20 videos × 15 min)

| Item | Estimate |
|---|---|
| Transcribe | 300 min → 60 free, ~240 × $0.024 ≈ $5.8 (free tier only in first 12 months) |
| S3 | < 5 GB → cents |
| Step Functions / Lambda / EventBridge | within free tier |
| LLM | $0 (Ollama local or free tier) |

## 10. Milestones

1. **Local slice:** transcript JSON → segments → cues → recipe with a free LLM, tests. ✅
2. Frames + vision estimates with Ollama vision model. ✅ code written locally; not yet run on a real video
3. AWS: S3 bucket, Transcribe job runner, CLI `--video s3://...`. ✅ code written; not yet run against AWS
4. Step Functions + EventBridge deployment (SAM), SNS review notification. ✅ template written and linted; not yet deployed
   Vision step in the cloud (bundled ffmpeg + Groq free vision model). ✅ tested with fakes; not yet run on AWS or a real Groq key
5. Gold set + evaluation script; tune prompts and cue rules.
6. Review page (`andaaz/review_ui/index.html`): one static page, vanilla JS, served locally by
   `python -m andaaz review` and in the cloud by a Lambda function URL with a per-review token in the
   link. Only flagged amounts are editable; her words stay verbatim. ✅ tested with fakes and in a local
   browser on a demo copy of a real run; not yet deployed
