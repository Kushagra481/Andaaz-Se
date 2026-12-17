# Deploying Andaaz Se to AWS

One SAM stack: S3 bucket (EventBridge on, encrypted, TLS-only, lifecycle rules), a Step Functions
state machine, five Lambdas (start, analyze, vision, recipe, review page), an SNS topic for reviews.

Upload `raw-videos/<name>.mp4` → recipe appears at `recipes/<name>.md`. If some amounts need checking,
`reviews/<name>.json` is written and the SNS email carries a private link to the review page.

## Prerequisites

- AWS CLI v2 and AWS SAM CLI, with credentials (`aws configure`)
- A free LLM API key. Default is Groq (`https://console.groq.com/keys`); the same key is used for
  the text model and the vision model. Ollama can't run in Lambda.

## 1. Store the LLM key (SSM Parameter Store standard tier is free)

```powershell
aws ssm put-parameter --name /andaaz/llm-api-key --type SecureString --value "YOUR_GROQ_KEY"
```

## 2. Build the Lambda bundle (Linux wheels, works from Windows)

```powershell
.venv\Scripts\python infra/build_lambda.py
```

## 3. Deploy

```powershell
sam deploy --template-file infra/template.yaml --stack-name andaaz-se --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides ReviewEmail=you@example.com
```

Optional parameters: `LlmProvider=gemini`, `LlmModel=...`, `VisionProvider=none` (skip visual
estimates), `VisionModel=...`, `LlmApiKeyParam=/other/name`,
`RawVideoRetentionDays=30`. Confirm the SNS subscription email if you set `ReviewEmail`.

## 4. Run

```powershell
$bucket = aws cloudformation describe-stacks --stack-name andaaz-se --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text
aws s3 cp dadi_halwa.mp4 "s3://$bucket/raw-videos/dadi_halwa.mp4"
```

Watch the execution in the Step Functions console. When it finishes:

```powershell
aws s3 cp "s3://$bucket/recipes/dadi_halwa.md" -
```

Frames the vision model looked at are in `work/dadi_halwa/frames/`, and its estimates are in
`work/dadi_halwa/cues.json`.

## 5. Review the flagged amounts

The review email contains a link like `https://<id>.lambda-url.<region>.on.aws/#v=dadi_halwa&t=<token>`.
Open it on a phone or computer, confirm or correct each amount; every choice rewrites
`recipes/dadi_halwa.json` and `.md`. The stack output `ReviewUrl` is the page's base address.

How the link is protected:
- The function URL is public (`AuthType: NONE`), but every API call needs the review's random token
  (`X-Review-Token` header, compared in constant time). Without it the page shows "This link does not work".
- The token sits after `#` in the link, so browsers never send it to servers or put it in logs;
  the page reads it and sends it only to its own API. Links expire after 30 days.
- Frames and video are shown through presigned S3 URLs that expire after an hour; the bucket stays private.
- Anyone with the link can change the amounts for that one recipe, so forward it only to family.

## Cost

Within free tiers except Transcribe after its free 60 min/month (first 12 months), about
$0.024/min. Step Functions: ~30 transitions per 15-min video (4,000 free/month).

## Remove everything

```powershell
aws s3 rm "s3://$bucket" --recursive
sam delete --stack-name andaaz-se
```

## Limits right now

- Vision is best effort: one model call per vague amount (max 25 per video), with backoff on HTTP 429.
  If the step fails, the recipe is still written and those amounts are flagged for review.
- Free LLM tiers are rate-limited; WriteRecipe retries 3 times with backoff (30 s, 60 s, 120 s).
- The bundle is 129 MB unzipped (ffmpeg is about 80 MB of it) and is shared by all five Lambdas.
- Free-tier providers may keep or train on what you send, including video frames. Get consent from
  the person filmed, or use `VisionProvider=none`.
