import io
import json
import re
from pathlib import Path

import pytest

from andaaz import cloud
from andaaz.llm import LLMConfig
from tests.test_pipeline import SAMPLE, FakeWriter

ROOT = Path(__file__).resolve().parents[1]


class FakeS3:
    def __init__(self):
        self.objects = {}

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = Body


class FakeTranscribe:
    def __init__(self):
        self.calls = []

    def start_transcription_job(self, **kwargs):
        self.calls.append(kwargs)


EVENT = {
    "source": "aws.s3",
    "detail-type": "Object Created",
    "detail": {"bucket": {"name": "andaaz-data"}, "object": {"key": "raw-videos/Dadi Halwa.mp4"}},
}


def test_video_id_from_key():
    assert cloud.video_id_from_key("raw-videos/Dadi Halwa.mp4") == "Dadi-Halwa"
    assert cloud.video_id_from_key("raw-videos/dadi_halwa.mov") == "dadi_halwa"


def test_start_handler_starts_multilanguage_job():
    t = FakeTranscribe()
    out = cloud.start_handler(EVENT, transcribe=t)
    assert out["video_id"] == "Dadi-Halwa" and out["bucket"] == "andaaz-data"
    call = t.calls[0]
    assert call["Media"] == {"MediaFileUri": "s3://andaaz-data/raw-videos/Dadi Halwa.mp4"}
    assert call["IdentifyMultipleLanguages"] is True
    assert call["LanguageOptions"] == ["hi-IN", "en-IN"]
    assert call["OutputKey"] == "transcripts/Dadi-Halwa.json"
    assert out["job_name"] == call["TranscriptionJobName"]
    # Transcribe job names: [0-9a-zA-Z._-]+, max 200
    assert re.fullmatch(r"[0-9a-zA-Z._-]{1,200}", out["job_name"])


def _state_after_start(s3):
    s3.objects[("andaaz-data", "transcripts/dadi_halwa.json")] = SAMPLE.read_bytes()
    return {"bucket": "andaaz-data", "key": "raw-videos/dadi_halwa.mp4", "video_id": "dadi_halwa",
            "job_name": "andaaz-dadi_halwa-1", "transcription": {"status": "COMPLETED"}}


def test_analyze_then_recipe_handlers_write_expected_objects():
    s3 = FakeS3()
    state = cloud.analyze_handler(_state_after_start(s3), s3=s3)
    assert state["segments"] == 10 and state["cues"] == 4
    assert ("andaaz-data", "work/dadi_halwa/segments.json") in s3.objects

    out = cloud.recipe_handler(state, s3=s3, writer=FakeWriter())
    keys = {k for _, k in s3.objects}
    assert {"recipes/dadi_halwa.json", "recipes/dadi_halwa.md", "reviews/dadi_halwa.json"} <= keys
    assert out["needs_review"] is True
    assert out["recipe_key"] == "recipes/dadi_halwa.md"
    assert out["title"] == "Gajar ka Halwa"
    # state stays small and JSON-serializable for Step Functions (256 KB limit)
    assert len(json.dumps(out)) < 10_000
    review = json.loads(s3.objects[("andaaz-data", "reviews/dadi_halwa.json")])
    assert review["status"] == "open" and review["notes"]


def test_analyze_rejects_empty_transcript():
    s3 = FakeS3()
    s3.objects[("b", "transcripts/v.json")] = json.dumps({"results": {"items": []}}).encode()
    with pytest.raises(ValueError, match="no speech"):
        cloud.analyze_handler({"bucket": "b", "video_id": "v"}, s3=s3)


def test_blank_cloudformation_params_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("ANDAAZ_LLM_PROVIDER", "groq")
    monkeypatch.setenv("ANDAAZ_LLM_MODEL", "")
    monkeypatch.setenv("ANDAAZ_LLM_BASE_URL", "")
    cfg = LLMConfig.from_env()
    assert cfg.provider == "openai"
    assert cfg.model == "llama-3.3-70b-versatile"
    assert cfg.base_url.startswith("https://api.groq.com")


# ---- state machine definition --------------------------------------------------------

ASL = json.loads((ROOT / "infra" / "statemachine.asl.json").read_text(encoding="utf-8"))


def _targets(state):
    yield state.get("Next")
    yield state.get("Default")
    for c in state.get("Choices", []):
        yield c.get("Next")
    for c in state.get("Catch", []):
        yield c.get("Next")


def test_asl_transitions_are_valid_and_all_states_reachable():
    states = ASL["States"]
    assert ASL["StartAt"] in states
    seen, todo = set(), [ASL["StartAt"]]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for t in filter(None, _targets(states[name])):
            assert t in states, f"{name} -> unknown state {t}"
            todo.append(t)
        if states[name]["Type"] not in ("Succeed", "Fail", "Choice"):
            assert "Next" in states[name] or states[name].get("End"), name
    assert seen == set(states), f"unreachable: {set(states) - seen}"


def test_asl_substitutions_match_template():
    template = (ROOT / "infra" / "template.yaml").read_text(encoding="utf-8")
    placeholders = set(re.findall(r"\$\{(\w+)\}", json.dumps(ASL)))
    assert placeholders == {"StartFunctionArn", "AnalyzeFunctionArn", "VisionFunctionArn", "RecipeFunctionArn", "ReviewTopicArn"}
    for p in placeholders:
        assert f"{p}:" in template, f"{p} missing from DefinitionSubstitutions"


def test_asl_handlers_exist():
    template = (ROOT / "infra" / "template.yaml").read_text(encoding="utf-8")
    for handler in re.findall(r"Handler: andaaz\.cloud\.(\w+)", template):
        assert callable(getattr(cloud, handler)), handler


def test_polling_loop_has_overall_timeout():
    assert ASL["TimeoutSeconds"] <= 7200
    assert ASL["States"]["IsTranscriptReady"]["Default"] == "WaitForTranscript"
