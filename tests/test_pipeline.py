import json
from pathlib import Path

import pytest

from andaaz.cues import detect_cues
from andaaz.models import Cue, Ingredient, Recipe, Segment, Step, Word
from andaaz.pipeline import run
from andaaz.recipe import apply_review_gate, build_prompt, needs_review, to_markdown
from andaaz.transcript import load_transcript, normalize, parse_words, segment

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "dadi_halwa_transcript.json"


def _seg(text, start=10.0):
    words, t = [], start
    for tok in text.split():
        words.append(Word(text=tok, start=t, end=t + 0.3))
        t += 0.4
    return Segment(id=0, start=start, end=t, text=text, confidence=0.9, words=words)


# ---- transcript parsing -------------------------------------------------------

def test_parse_skips_punctuation_timing_and_reads_language():
    data = {"results": {"language_code": "hi-IN", "items": [
        {"type": "pronunciation", "start_time": "0.5", "end_time": "0.8", "language_code": "hi-IN",
         "alternatives": [{"confidence": "0.9", "content": "गाजर"}]},
        {"type": "punctuation", "alternatives": [{"confidence": "0.0", "content": "।"}]},
    ]}}
    items, lang = parse_words(data)
    assert lang == "hi-IN"
    assert isinstance(items[0], Word) and items[0].start == 0.5 and items[0].language == "hi-IN"
    assert items[1] == "।"


def test_segment_splits_on_danda_and_long_pause():
    w = lambda txt, s: Word(text=txt, start=s, end=s + 0.3)
    items = [w("a", 0), w("b", 0.4), "।", w("c", 1.0), w("d", 5.0)]
    segs = segment(items)
    assert [s.text for s in segs] == ["a b।", "c", "d"]
    assert segs[2].start == 5.0


def test_sample_loads_into_ten_segments():
    t = load_transcript(SAMPLE)
    assert t.video_id == "dadi_halwa"
    assert len(t.segments) == 10
    assert t.segments[0].start == pytest.approx(0.5)
    assert "गाजर" in t.segments[0].text


# ---- cue detection --------------------------------------------------------------

def test_nukta_forms_are_normalized():
    composed = "ड़"          # ड़ as one code point
    decomposed = "ड़"  # ड + nukta
    assert normalize("थो" + composed + "ा") == normalize("थो" + decomposed + "ा")


def test_detects_devanagari_and_prefers_longest_phrase():
    cues = detect_cues([_seg("कड़ाही में थोड़ा सा घी डालो")])
    assert len(cues) == 1
    assert cues[0].phrase == "थोड़ा सा"
    assert cues[0].kind == "small_amount"
    # time is the start of the word "थोड़ा" (third token)
    assert cues[0].time == pytest.approx(10.8)
    assert cues[0].window == pytest.approx((8.8, 12.8))


def test_detects_romanized_hinglish():
    kinds = {c.kind for c in detect_cues([_seg("ek chutki namak aur thoda sa ghee itna daalo")])}
    assert kinds == {"pinch", "small_amount", "gesture_reference"}


def test_no_false_match_inside_other_words():
    assert detect_cues([_seg("spoonful of sugar")]) == []


def test_matches_word_followed_by_danda():
    cues = detect_cues([_seg("चीनी डालो, एक कटोरी।")])
    assert [c.kind for c in cues] == ["bowl"]


def test_sample_cues():
    cues = detect_cues(load_transcript(SAMPLE).segments)
    assert [c.kind for c in cues] == ["small_amount", "bowl", "pinch", "small_amount"]
    assert [c.id for c in cues] == [0, 1, 2, 3]


# ---- review gate ------------------------------------------------------------------

def _cue(phrase="थोड़ा सा", t=41.0, source="none", conf=0.0):
    return Cue(id=0, segment_id=2, phrase=phrase, kind="small_amount", time=t, window=(t - 2, t + 2),
               context="", source=source, confidence=conf)


def _recipe(**ing):
    base = dict(name="Ghee", quantity_raw="थोड़ा सा", quantity_estimate="1-2 tbsp", confidence=0.8, evidence=[40.0])
    base.update(ing)
    return Recipe(title="Gajar ka Halwa", ingredients=[Ingredient(**base)],
                  steps=[Step(number=1, text="Heat ghee.")])


def test_gate_flags_unresolved_vague_amount_even_if_llm_is_confident():
    r = apply_review_gate(_recipe(), [_cue()])
    assert r.ingredients[0].needs_review
    assert any("no visual check" in n for n in r.review_notes)
    assert needs_review(r)


def test_gate_passes_vision_resolved_confident_item():
    r = apply_review_gate(_recipe(), [_cue(source="vision", conf=0.8)])
    assert not r.ingredients[0].needs_review
    assert r.review_notes == []


@pytest.mark.parametrize("override,reason", [
    ({"confidence": 0.3}, "low confidence"),
    ({"evidence": []}, "not tied"),
    ({"quantity_raw": "", "quantity_estimate": ""}, "no amount"),
])
def test_gate_reasons(override, reason):
    r = apply_review_gate(_recipe(**override), [])
    assert r.ingredients[0].needs_review
    assert reason in r.review_notes[0]


@pytest.mark.parametrize("raw,expected", [
    ("एक किलो", "1 kg"), ("एक लीटर", "1 litre"), ("500 gram", "500 g"), ("aadha cup", "1/2 cup"),
    ("थोड़ा सा", None), ("एक कटोरी", None), ("", None),
])
def test_exact_quantity(raw, expected):
    from andaaz.recipe import exact_quantity

    assert exact_quantity(raw) == expected


def test_gate_overrides_fuzzed_precise_amount():
    r = apply_review_gate(_recipe(name="Milk", quantity_raw="एक लीटर", quantity_estimate="1-2 cups",
                                  confidence=0.5, evidence=[120.0]), [])
    assert r.ingredients[0].quantity_estimate == "1 litre"
    assert not r.ingredients[0].needs_review


def test_gate_clears_llm_flag_on_exact_amount():
    """She said 'एक किलो': the family should not be asked to confirm 1 kg, even if the LLM flagged it."""
    r = _recipe(name="Carrots", quantity_raw="एक किलो", quantity_estimate="1 kg", confidence=0.5,
                needs_review=True, evidence=[0.5])
    r.review_notes = ["Carrots: low confidence (0.50)", "General: check timings"]
    r = apply_review_gate(r, [])
    assert not r.ingredients[0].needs_review
    assert r.review_notes == ["General: check timings"]


def test_gate_is_idempotent():
    r = apply_review_gate(_recipe(confidence=0.1), [])
    r = apply_review_gate(r, [])
    assert len(r.review_notes) == 1


# ---- parsing model text -------------------------------------------------------------

@pytest.mark.parametrize("text", [
    '{"title": "Gajar ka Halwa", "ingredients": [], "steps": []}',
    'Here you go:\n```json\n{"name": "Recipe", "arguments": {"title": "Gajar ka Halwa", "ingredients": [], "steps": []}}\n```',
    '{"name": "Recipe", "arguments": "{\\"title\\": \\"Gajar ka Halwa\\", \\"ingredients\\": [], \\"steps\\": []}"}',
])
def test_parse_recipe_text_unwraps(text):
    from andaaz.recipe import parse_recipe_text

    assert parse_recipe_text(text).title == "Gajar ka Halwa"


def test_parse_recipe_text_rejects_non_json():
    from andaaz.recipe import parse_recipe_text

    with pytest.raises(ValueError):
        parse_recipe_text("sorry, I can't")


# ---- prompt + markdown --------------------------------------------------------------

def test_prompt_contains_timestamps_and_cues():
    t = load_transcript(SAMPLE)
    prompt = build_prompt(t, detect_cues(t.segments))
    assert "[40.0-" in prompt
    assert '"थोड़ा सा" (small_amount)' in prompt
    assert "no visual estimate" in prompt
    assert "- चीनी = sugar (cheeni)" in prompt
    assert "केसर" not in prompt  # only words that appear in the transcript


def test_markdown_shows_dadis_words_and_flags():
    md = to_markdown(apply_review_gate(_recipe(), [_cue()]))
    assert 'dadi said: "थोड़ा सा"' in md
    assert "⚠️ check" in md
    assert "## For the reviewer" in md


# ---- end to end with a fake LLM -------------------------------------------------------

class FakeWriter:
    def __init__(self):
        self.prompts = []

    def write(self, prompt):
        self.prompts.append(prompt)
        return Recipe(
            title="Gajar ka Halwa",
            ingredients=[
                Ingredient(name="Carrots (gajar)", quantity_raw="एक किलो", quantity_estimate="1 kg", confidence=0.95, evidence=[0.5]),
                Ingredient(name="Ghee", quantity_raw="थोड़ा सा", quantity_estimate="1-2 tbsp", confidence=0.7, evidence=[40.0]),
                Ingredient(name="Milk", quantity_raw="एक लीटर", quantity_estimate="1 litre", confidence=0.95, evidence=[120.0]),
            ],
            steps=[Step(number=1, text="Wash, peel and grate the carrots.", start=0.5, end=10.0),
                   Step(number=2, text="Cook carrots in ghee, then milk, then add sugar.", start=40.0, end=610.0)],
        )


def test_run_end_to_end_writes_all_artifacts(tmp_path):
    writer = FakeWriter()
    result = run(SAMPLE, tmp_path, writer)
    for name in ["segments.json", "cues.json", "recipe.json", "recipe.md", "review.json"]:
        assert (tmp_path / name).exists(), name
    assert len(writer.prompts) == 1
    # ghee came from an unresolved "थोड़ा सा" cue -> flagged; carrots are fine
    flags = {i.name: i.needs_review for i in result.recipe.ingredients}
    assert flags == {"Carrots (gajar)": False, "Ghee": True, "Milk": False}
    assert result.needs_review
    saved = json.loads((tmp_path / "cues.json").read_text(encoding="utf-8"))
    assert len(saved["cues"]) == 4


def test_vision_failure_keeps_pipeline_running(tmp_path, monkeypatch):
    import andaaz.vision as vision

    monkeypatch.setattr(vision, "ffmpeg_available", lambda: True)

    def boom(*a, **k):
        raise RuntimeError("no video")

    monkeypatch.setattr(vision, "extract_frames", boom)
    result = run(SAMPLE, tmp_path, FakeWriter(), video_path="missing.mp4", vision=object())
    assert all(c.source == "none" for c in result.cues)
