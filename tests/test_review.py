import json
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from andaaz import cloud
from andaaz.models import Recipe
from andaaz.pipeline import run
from andaaz.recipe import apply_review_gate
from andaaz.review import (LocalStore, ReviewError, apply_decisions, build_view, check_token, new_review)
from tests.test_cloud import FakeS3
from tests.test_pipeline import SAMPLE, FakeWriter


@pytest.fixture
def out(tmp_path):
    """A pipeline output folder: Ghee flagged (vague, unverified), Carrots and Milk fine."""
    d = tmp_path / "dadi_halwa"
    run(SAMPLE, d, FakeWriter())
    frames = d / "frames"
    frames.mkdir()
    for i in range(3):
        (frames / f"cue000_{i}.jpg").write_bytes(b"\xff\xd8fake")
    return d


def _ghee(view):
    return next(i for i in view["items"] if i["name"] == "Ghee")


# ---- view -------------------------------------------------------------------------------------

def test_view_lists_only_flagged_items_with_evidence(out):
    view = build_view(LocalStore(out), "dadi_halwa")
    assert [i["name"] for i in view["items"]] == ["Ghee"]
    assert {c["name"] for c in view["confirmed"]} == {"Carrots (gajar)", "Milk"}
    ghee = _ghee(view)
    assert ghee["quantity_raw"] == "थोड़ा सा" and ghee["status"] == "waiting"
    assert ghee["time"] == 40.0
    assert ghee["frames"] == [f"/files/frames/cue000_{i}.jpg" for i in range(3)]
    assert "थोड़ा सा घी" in ghee["lines"][0]["text"]
    assert view["waiting"] == 1 and view["status"] == "open"
    assert view["video_url"] is None


# ---- decisions -----------------------------------------------------------------------------------

def test_confirm_resolves_review_and_rewrites_files(out):
    store = LocalStore(out)
    idx = _ghee(build_view(store, "dadi_halwa"))["index"]
    view = apply_decisions(store, "dadi_halwa", {"decisions": [{"index": idx, "action": "confirm", "note": "yes, half a spoon"}]})
    assert view["status"] == "resolved" and view["waiting"] == 0
    assert _ghee(view)["status"] == "checked"
    recipe = Recipe.model_validate_json((out / "recipe.json").read_text(encoding="utf-8"))
    ghee = recipe.ingredients[idx]
    assert ghee.reviewed and not ghee.needs_review and ghee.reviewer_note == "yes, half a spoon"
    assert ghee.quantity_estimate == "1-2 tbsp" and ghee.confidence >= 0.9
    assert not any(n.startswith("Ghee:") for n in recipe.review_notes)
    assert "✓ checked by family" in (out / "recipe.md").read_text(encoding="utf-8")
    assert json.loads((out / "review.json").read_text(encoding="utf-8"))["status"] == "resolved"


def test_change_sets_new_amount(out):
    store = LocalStore(out)
    idx = _ghee(build_view(store, "dadi_halwa"))["index"]
    apply_decisions(store, "dadi_halwa", {"decisions": [{"index": idx, "action": "change", "quantity": "1 tsp"}]})
    recipe = Recipe.model_validate_json((out / "recipe.json").read_text(encoding="utf-8"))
    assert recipe.ingredients[idx].quantity_estimate == "1 tsp"
    assert recipe.ingredients[idx].quantity_raw == "थोड़ा सा"  # her words never change


def test_checked_item_can_be_changed_again(out):
    store = LocalStore(out)
    idx = _ghee(build_view(store, "dadi_halwa"))["index"]
    apply_decisions(store, "dadi_halwa", {"decisions": [{"index": idx, "action": "confirm"}]})
    view = apply_decisions(store, "dadi_halwa", {"decisions": [{"index": idx, "action": "change", "quantity": "2 tbsp"}]})
    assert _ghee(view)["quantity_estimate"] == "2 tbsp"


@pytest.mark.parametrize("payload,msg", [
    ({}, "Nothing to save"),
    ({"decisions": [{"index": 99, "action": "confirm"}]}, "Unknown item"),
    ({"decisions": [{"index": 0, "action": "confirm"}]}, "was not flagged"),  # carrots
    ({"decisions": [{"index": "GHEE", "action": "confirm"}]}, "Unknown item"),
    ({"decisions": [{"index": 1, "action": "delete"}]}, "Unknown action"),
    ({"decisions": [{"index": 1, "action": "change", "quantity": "  "}]}, "Write the amount"),
    ({"decisions": [{"index": 1, "action": "change", "quantity": "x" * 81}]}, "too long"),
    ({"decisions": [{"index": 1, "action": "confirm", "note": "x" * 301}]}, "too long"),
])
def test_invalid_decisions_rejected_and_nothing_written(out, payload, msg):
    before = (out / "recipe.json").read_text(encoding="utf-8")
    with pytest.raises(ReviewError, match=msg) as exc:
        apply_decisions(LocalStore(out), "dadi_halwa", payload)
    assert exc.value.status == 400
    assert (out / "recipe.json").read_text(encoding="utf-8") == before


def test_review_gate_never_reflags_a_reviewed_item(out):
    store = LocalStore(out)
    idx = _ghee(build_view(store, "dadi_halwa"))["index"]
    apply_decisions(store, "dadi_halwa", {"decisions": [{"index": idx, "action": "confirm"}]})
    recipe, cues, _, _ = store.load("dadi_halwa")
    assert not apply_review_gate(recipe, cues).ingredients[idx].needs_review


def test_review_fields_are_hidden_from_llm_schema():
    props = Recipe.model_json_schema()["$defs"]["Ingredient"]["properties"]
    assert "reviewed" not in props and "reviewer_note" not in props


# ---- token ------------------------------------------------------------------------------------------

def test_token_check():
    review = new_review("v", Recipe(title="t", ingredients=[], steps=[]))
    check_token(review, review["token"])
    for bad in (None, "", "wrong"):
        with pytest.raises(ReviewError) as exc:
            check_token(review, bad)
        assert exc.value.status == 403
    with pytest.raises(ReviewError, match="expired"):
        check_token(review, review["token"], now=time.time() + 31 * 24 * 3600)


# ---- local server over real HTTP ------------------------------------------------------------------------

@pytest.fixture
def server(out, tmp_path):
    from http.server import ThreadingHTTPServer

    from andaaz.review_server import make_handler

    video = tmp_path / "v.mp4"
    video.write_bytes(bytes(range(256)) * 40)  # 10,240 bytes
    store = LocalStore(out, video)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", out
    httpd.shutdown()
    httpd.server_close()


def _req(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_server_get_and_post(server):
    base, out = server
    status, headers, page = _req(f"{base}/")
    assert status == 200 and b"/api/review" in page and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    status, _, body = _req(f"{base}/api/review?video=dadi_halwa")
    view = json.loads(body)
    assert status == 200 and view["video_url"] == "/files/video"
    idx = _ghee(view)["index"]
    data = json.dumps({"decisions": [{"index": idx, "action": "confirm"}]}).encode()
    status, _, body = _req(f"{base}/api/review?video=dadi_halwa", data, {"Content-Type": "application/json"})
    assert status == 200 and json.loads(body)["status"] == "resolved"


def test_server_rejects_bad_requests(server):
    base, _ = server
    assert _req(f"{base}/api/review?video=other")[0] == 404
    assert _req(f"{base}/files/frames/..%2F..%2Frecipe.json")[0] == 404
    assert _req(f"{base}/files/frames/secret.txt")[0] == 404
    assert _req(f"{base}/api/review?video=dadi_halwa", b"not json")[0] == 400
    status, _, body = _req(f"{base}/api/review?video=dadi_halwa", json.dumps({"decisions": [{"index": 0, "action": "confirm"}]}).encode())
    assert status == 400 and "not flagged" in json.loads(body)["error"]


def test_server_serves_frames_and_video_ranges(server):
    base, _ = server
    status, headers, body = _req(f"{base}/files/frames/cue000_0.jpg")
    assert status == 200 and headers["Content-Type"] == "image/jpeg" and body.startswith(b"\xff\xd8")
    status, headers, body = _req(f"{base}/files/video", headers={"Range": "bytes=100-199"})
    assert status == 206 and len(body) == 100 and body[0] == 100
    assert headers["Content-Range"] == "bytes 100-199/10240"
    status, headers, body = _req(f"{base}/files/video", headers={"Range": "bytes=-10"})
    assert status == 206 and len(body) == 10
    assert _req(f"{base}/files/video", headers={"Range": "bytes=99999-"})[0] == 416


# ---- cloud: Lambda function URL -------------------------------------------------------------------------

class ReviewS3(FakeS3):
    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://s3.example/{Params['Key']}?sig=1"

    def list_objects_v2(self, Bucket, Prefix):
        return {"Contents": [{"Key": k} for b, k in self.objects if b == Bucket and k.startswith(Prefix)]}


@pytest.fixture
def cloud_review(monkeypatch):
    from tests.test_cloud import _state_after_start

    s3 = ReviewS3()
    state = cloud.analyze_handler(_state_after_start(s3), s3=s3)
    monkeypatch.setenv("REVIEW_URL", "https://abc.lambda-url.us-east-1.on.aws/")
    out = cloud.recipe_handler(state, s3=s3, writer=FakeWriter())
    for i in range(3):
        s3.objects[("andaaz-data", f"work/dadi_halwa/frames/cue000_{i}.jpg")] = b"jpg"
    monkeypatch.setenv("BUCKET", "andaaz-data")
    return s3, out


def _event(method="GET", path="/api/review", video="dadi_halwa", token=None, body=None):
    return {
        "rawPath": path,
        "requestContext": {"http": {"method": method}},
        "queryStringParameters": {"video": video} if video is not None else None,
        "headers": {"x-review-token": token} if token else {},
        "body": body,
        "isBase64Encoded": False,
    }


def test_recipe_handler_builds_link_with_token_in_fragment(cloud_review):
    s3, out = cloud_review
    review = json.loads(s3.objects[("andaaz-data", "reviews/dadi_halwa.json")])
    assert out["review_link"] == f"https://abc.lambda-url.us-east-1.on.aws/#v=dadi_halwa&t={review['token']}"
    assert review["video_key"] == "raw-videos/dadi_halwa.mp4"


def test_cloud_review_requires_token(cloud_review):
    s3, _ = cloud_review
    assert cloud.review_handler(_event(), s3=s3)["statusCode"] == 403
    assert cloud.review_handler(_event(token="nope"), s3=s3)["statusCode"] == 403
    assert cloud.review_handler(_event(video="../x", token="t"), s3=s3)["statusCode"] == 404
    assert cloud.review_handler(_event(video="missing", token="t"), s3=s3)["statusCode"] == 404


def test_cloud_review_get_and_post(cloud_review):
    s3, _ = cloud_review
    token = json.loads(s3.objects[("andaaz-data", "reviews/dadi_halwa.json")])["token"]
    resp = cloud.review_handler(_event(token=token), s3=s3)
    assert resp["statusCode"] == 200
    assert "Content-Security-Policy" in resp["headers"]
    view = json.loads(resp["body"])
    ghee = _ghee(view)
    assert ghee["frames"][0].startswith("https://s3.example/work/dadi_halwa/frames/cue000_0.jpg")
    assert view["video_url"] == "https://s3.example/raw-videos/dadi_halwa.mp4?sig=1"

    body = json.dumps({"decisions": [{"index": ghee["index"], "action": "change", "quantity": "1 tbsp"}]})
    resp = cloud.review_handler(_event("POST", token=token, body=body), s3=s3)
    assert resp["statusCode"] == 200 and json.loads(resp["body"])["status"] == "resolved"
    recipe = json.loads(s3.objects[("andaaz-data", "recipes/dadi_halwa.json")])
    assert next(i for i in recipe["ingredients"] if i["name"] == "Ghee")["quantity_estimate"] == "1 tbsp"
    assert b"checked by family" in s3.objects[("andaaz-data", "recipes/dadi_halwa.md")]


def test_cloud_review_unknown_route(cloud_review):
    s3, _ = cloud_review
    assert cloud.review_handler(_event(path="/admin"), s3=s3)["statusCode"] == 404
    assert cloud.review_handler(_event(method="DELETE", token="x"), s3=s3)["statusCode"] == 404
