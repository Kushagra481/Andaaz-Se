import base64
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from andaaz import cloud, vision
from andaaz.models import Cue
from tests.test_cloud import FakeS3, _state_after_start


def _cue(t=2.0, cid=0):
    return Cue(id=cid, segment_id=0, phrase="थोड़ा सा", kind="small_amount", time=t,
               window=(max(0.0, t - 1), t + 1), context="थोड़ा सा घी डालो")


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    exe = vision.ffmpeg_exe()
    if exe is None:
        pytest.skip("no ffmpeg")
    path = tmp_path_factory.mktemp("vid") / "test.mp4"
    subprocess.run([exe, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x240:rate=10",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


# ---- frames (real ffmpeg) ---------------------------------------------------------------

def test_extract_three_frames_across_cue_window(video, tmp_path):
    frames = vision.extract_frames(video, _cue(), tmp_path)
    assert [f.name for f in frames] == ["cue000_0.jpg", "cue000_1.jpg", "cue000_2.jpg"]
    assert all(f.read_bytes()[:2] == b"\xff\xd8" for f in frames)  # JPEG magic


# ---- response parsing ---------------------------------------------------------------------

def test_parse_estimate_clamps_and_marks_source():
    c = vision.parse_estimate(_cue(), 'Sure: {"estimate": "1-2 tbsp", "confidence": 1.7, "observation": "half spoon"}')
    assert (c.estimate, c.confidence, c.source, c.observation) == ("1-2 tbsp", 1.0, "vision", "half spoon")


def test_parse_estimate_bad_confidence_is_zero():
    assert vision.parse_estimate(_cue(), '{"estimate": "?", "confidence": "high"}').confidence == 0.0


def test_parse_estimate_rejects_non_json():
    with pytest.raises(ValueError):
        vision.parse_estimate(_cue(), "I cannot see anything")


# ---- OpenAI-compatible client against a local fake server ------------------------------------

class _Handler(BaseHTTPRequestHandler):
    requests: list = []
    fail_first: int = 0

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        if type(self).fail_first > 0:
            type(self).fail_first -= 1
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.end_headers()
            return
        reply = {"choices": [{"message": {"content": json.dumps(
            {"estimate": "1 tbsp", "confidence": 0.8, "observation": "one spoon of ghee"})}}]}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_api():
    _Handler.requests, _Handler.fail_first = [], 0
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", _Handler
    server.shutdown()


def test_openai_compat_request_shape_and_retry_on_429(video, tmp_path, fake_api):
    base, handler = fake_api
    handler.fail_first = 1
    frames = vision.extract_frames(video, _cue(), tmp_path)
    model = vision.OpenAICompatVision(model="qwen/qwen3.8-27b", base_url=base, api_key="k")
    out = model.estimate(_cue(), frames)

    assert out.estimate == "1 tbsp" and out.confidence == 0.8 and out.source == "vision"
    assert len(handler.requests) == 2  # one 429, then success
    req = handler.requests[-1]
    assert req["path"] == "/v1/chat/completions"
    assert req["auth"] == "Bearer k"
    body = req["body"]
    assert body["model"] == "qwen/qwen3.8-27b"
    assert body["response_format"] == {"type": "json_object"}
    parts = body["messages"][0]["content"]
    assert parts[0]["type"] == "text" and "थोड़ा सा" in parts[0]["text"]
    images = [p for p in parts if p["type"] == "image_url"]
    assert len(images) == 3  # Groq's limit
    assert images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    base64.b64decode(images[0]["image_url"]["url"].split(",", 1)[1])


def test_build_vision_from_env(monkeypatch):
    monkeypatch.setenv("ANDAAZ_VISION_PROVIDER", "groq")
    monkeypatch.setenv("ANDAAZ_VISION_MODEL", "")
    monkeypatch.delenv("ANDAAZ_VISION_API_KEY", raising=False)
    monkeypatch.setenv("ANDAAZ_LLM_API_KEY", "shared")
    v = vision.build_vision_from_env()
    assert isinstance(v, vision.OpenAICompatVision)
    assert v.model == "qwen/qwen3.8-27b" and v.api_key == "shared"
    assert v.base_url == "https://api.groq.com/openai/v1"
    monkeypatch.setenv("ANDAAZ_VISION_PROVIDER", "ollama")
    assert isinstance(vision.build_vision_from_env(), vision.OllamaVision)


# ---- resolve_cues ------------------------------------------------------------------------------

class FakeVision:
    def __init__(self, fail_ids=()):
        self.fail_ids, self.calls = set(fail_ids), []

    def estimate(self, cue, frames):
        self.calls.append((cue.id, len(frames)))
        if cue.id in self.fail_ids:
            raise RuntimeError("model down")
        return cue.model_copy(update={"estimate": "1 tbsp", "confidence": 0.7, "source": "vision"})


def test_resolve_cues_best_effort_and_max_cues(video, tmp_path):
    cues = [_cue(1.5, 0), _cue(3.0, 1), _cue(4.5, 2)]
    fv = FakeVision(fail_ids={1})
    out = vision.resolve_cues(cues, video, tmp_path, fv, max_cues=2)
    assert [c.source for c in out] == ["vision", "none", "none"]  # 1 failed, 2 over the cap
    assert fv.calls == [(0, 3), (1, 3)]


# ---- cloud handler ---------------------------------------------------------------------------------

class VisionS3(FakeS3):
    def __init__(self, video_path, url_works=True):
        super().__init__()
        self.video_path, self.url_works, self.downloads = video_path, url_works, 0

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return str(self.video_path) if self.url_works else "https://invalid.invalid/video.mp4"

    def download_file(self, bucket, key, dest):
        self.downloads += 1
        with open(self.video_path, "rb") as src, open(dest, "wb") as dst:
            dst.write(src.read())


def _analyzed(s3):
    state = cloud.analyze_handler(_state_after_start(s3), s3=s3)
    # squeeze the sample's cue times into the 6 s test video
    data = json.loads(s3.objects[("andaaz-data", "work/dadi_halwa/cues.json")])
    for i, c in enumerate(data["cues"]):
        c["time"], c["window"] = 1.0 + i, [max(0.0, i), 2.0 + i]
    s3.objects[("andaaz-data", "work/dadi_halwa/cues.json")] = json.dumps(data).encode()
    return state


def test_vision_handler_updates_cues_and_saves_frames(video):
    s3 = VisionS3(video)
    out = cloud.vision_handler(_analyzed(s3), s3=s3, vision=FakeVision())
    assert out["vision"] == {"checked": 4, "estimated": 4}
    assert s3.downloads == 0
    cues = json.loads(s3.objects[("andaaz-data", "work/dadi_halwa/cues.json")])["cues"]
    assert all(c["source"] == "vision" for c in cues)
    frames = [k for _, k in s3.objects if k.startswith("work/dadi_halwa/frames/")]
    assert len(frames) == 12


def test_vision_handler_falls_back_to_download_when_url_unreadable(video):
    s3 = VisionS3(video, url_works=False)
    out = cloud.vision_handler(_analyzed(s3), s3=s3, vision=FakeVision())
    assert s3.downloads == 1
    assert out["vision"]["estimated"] == 4


def test_vision_handler_model_failure_does_not_download_again(video):
    s3 = VisionS3(video)
    out = cloud.vision_handler(_analyzed(s3), s3=s3, vision=FakeVision(fail_ids={0, 1, 2, 3}))
    assert s3.downloads == 0
    assert out["vision"]["estimated"] == 0


def test_vision_handler_provider_none_skips(monkeypatch):
    monkeypatch.setenv("ANDAAZ_VISION_PROVIDER", "none")
    s3 = FakeS3()
    out = cloud.vision_handler(_analyzed(s3), s3=s3)
    assert out["vision"] == {"checked": 0, "estimated": 0}


def test_recipe_after_vision_clears_vague_flags(video):
    from tests.test_pipeline import FakeWriter

    s3 = VisionS3(video)
    state = cloud.vision_handler(_analyzed(s3), s3=s3, vision=FakeVision())
    out = cloud.recipe_handler(state, s3=s3, writer=FakeWriter())
    recipe = json.loads(s3.objects[("andaaz-data", "recipes/dadi_halwa.json")])
    ghee = next(i for i in recipe["ingredients"] if i["name"] == "Ghee")
    # cue was verified visually and the LLM's confidence is 0.7 -> no flag
    assert ghee["needs_review"] is False
    assert out["needs_review"] is False
