"""Amazon S3 + Transcribe helpers (used by the CLI; Lambdas will reuse them)."""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path


def _split_s3(uri: str) -> tuple[str, str]:
    m = re.match(r"s3://([^/]+)/(.+)", uri)
    if not m:
        raise ValueError(f"not an s3:// URI: {uri}")
    return m.group(1), m.group(2)


def upload(path: str | Path, bucket: str, key: str, s3=None) -> str:
    import boto3

    s3 = s3 or boto3.client("s3")
    s3.upload_file(str(path), bucket, key, ExtraArgs={"ServerSideEncryption": "AES256"})
    return f"s3://{bucket}/{key}"


def start_transcription(media_uri: str, output_bucket: str, video_id: str, transcribe=None) -> str:
    """Start a batch job with Hindi + Indian English multi-language identification."""
    import boto3

    transcribe = transcribe or boto3.client("transcribe")
    safe_id = re.sub(r"[^0-9a-zA-Z._-]", "-", video_id)
    job_name = f"andaaz-{safe_id}-{uuid.uuid4().hex[:8]}"
    transcribe.start_transcription_job(
        TranscriptionJobName=job_name,
        Media={"MediaFileUri": media_uri},
        IdentifyMultipleLanguages=True,
        LanguageOptions=["hi-IN", "en-IN"],
        OutputBucketName=output_bucket,
        OutputKey=f"transcripts/{safe_id}.json",
    )
    return job_name


def wait_for_transcription(job_name: str, transcribe=None, poll: float = 10, timeout: float = 3600) -> dict:
    """CLI only. In the cloud, the EventBridge job-state event resumes the state machine instead."""
    import boto3

    transcribe = transcribe or boto3.client("transcribe")
    deadline = time.monotonic() + timeout
    while True:
        job = transcribe.get_transcription_job(TranscriptionJobName=job_name)["TranscriptionJob"]
        status = job["TranscriptionJobStatus"]
        if status == "COMPLETED":
            return job
        if status == "FAILED":
            raise RuntimeError(f"Transcribe job {job_name} failed: {job.get('FailureReason')}")
        if time.monotonic() > deadline:
            raise TimeoutError(f"Transcribe job {job_name} still {status} after {timeout}s")
        time.sleep(poll)


def download_transcript(output_bucket: str, video_id: str, dest: str | Path, s3=None) -> Path:
    import boto3

    s3 = s3 or boto3.client("s3")
    safe_id = re.sub(r"[^0-9a-zA-Z._-]", "-", video_id)
    obj = s3.get_object(Bucket=output_bucket, Key=f"transcripts/{safe_id}.json")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(json.loads(obj["Body"].read()), ensure_ascii=False, indent=2), encoding="utf-8")
    return dest
