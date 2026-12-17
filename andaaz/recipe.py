"""Write the recipe with a Strands agent and a free LLM, then apply the review gate."""

from __future__ import annotations

import json
import logging
import re
from typing import Protocol

from .models import Cue, Recipe, Transcript
from .transcript import normalize

log = logging.getLogger(__name__)

REVIEW_THRESHOLD = 0.6

SYSTEM_PROMPT = """You turn a transcript of an Indian home cook (often a grandmother speaking Hindi or Hinglish)
into a clear recipe for a complete beginner, written in English.

Rules:
- Use only what the cook says or does. Do not add ingredients or steps she did not mention.
- The title is the dish name (e.g. "Gajar ka Halwa"), never the cook's name.
- Copy her own words for amounts into quantity_raw exactly as written in the transcript
  (e.g. "थोड़ा सा", "एक किलो"), not a category like "small_amount". Put a plain
  estimate in quantity_estimate (e.g. "1-2 tbsp"). Use a range when unsure. Never turn a vague
  amount into a precise one without evidence.
- If a vision estimate is given for a quantity cue, prefer it and copy its confidence.
- Set confidence below 0.6 and needs_review=true when you are guessing.
- Fill evidence with the [start] timestamps of the lines where each ingredient is mentioned.
- Keep steps in the order the cook does them; give each step the start/end time of its lines.
- Add short review_notes for anything unclear (inaudible words, missing amounts, odd order).
"""


class RecipeWriter(Protocol):
    def write(self, prompt: str) -> Recipe: ...


class StrandsRecipeWriter:
    """Single-purpose Strands agent with structured output. No tools: the pipeline order is fixed."""

    def __init__(self, model=None, retries: int = 1):
        from strands import Agent

        from .llm import build_model

        self._agent_factory = lambda: Agent(
            model=model or build_model(),
            system_prompt=SYSTEM_PROMPT,
            callback_handler=None,
        )
        self.retries = retries

    def write(self, prompt: str) -> Recipe:
        """Try native structured output first; small local models often can't do forced tool
        calls, so later attempts ask for plain JSON and parse it ourselves."""
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                if attempt == 0:
                    result = self._agent_factory()(prompt, structured_output_model=Recipe)
                    return result.structured_output
                schema = json.dumps(Recipe.model_json_schema(), ensure_ascii=False)
                result = self._agent_factory()(
                    f"{prompt}\n\nReply with ONLY one JSON object (no markdown, no wrapper) "
                    f"that matches this JSON schema:\n{schema}"
                )
                return parse_recipe_text(str(result))
            except Exception as exc:  # malformed output, rate limit, ...
                last = exc
                log.warning("recipe generation attempt %d failed: %s", attempt + 1, str(exc)[:300])
        raise RuntimeError(f"recipe generation failed after {self.retries + 1} attempts") from last


def parse_recipe_text(text: str) -> Recipe:
    """Pull a Recipe out of model text: strips code fences and tool-call wrappers like
    {"name": "Recipe", "arguments": {...}}."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in model output")
    data = json.loads(text[start:end + 1])
    for key in ("arguments", "parameters", "input"):
        if isinstance(data, dict) and "title" not in data and key in data:
            data = data[key]
            if isinstance(data, str):
                data = json.loads(data)
    return Recipe.model_validate(data)


# Small models mistranslate common kitchen words, so we pass the meanings of the ones that appear.
GLOSSARY = {
    "गाजर": "carrots (gajar)", "दूध": "milk (doodh)", "चीनी": "sugar (cheeni)", "शक्कर": "sugar (shakkar)",
    "घी": "ghee", "इलायची": "cardamom (elaichi)", "काजू": "cashews (kaju)", "बादाम": "almonds (badam)",
    "किशमिश": "raisins (kishmish)", "पिस्ता": "pistachios", "खोया": "khoya / milk solids", "मावा": "khoya / milk solids",
    "केसर": "saffron (kesar)", "नमक": "salt (namak)", "मिर्च": "chilli (mirch)", "हल्दी": "turmeric (haldi)",
    "जीरा": "cumin (jeera)", "सौंफ": "fennel (saunf)", "तेल": "oil (tel)", "पानी": "water (paani)",
    "कड़ाही": "kadhai / deep pan", "कटोरी": "katori, a small bowl (about 150 ml)",
    "चम्मच": "spoon", "चुटकी": "a pinch", "मुट्ठी": "a handful", "आंच": "flame / heat",
    "भूनो": "roast / sauté", "धीमी": "low", "पकने": "to cook",
}


def build_prompt(transcript: Transcript, cues: list[Cue]) -> str:
    lines = [f"[{s.start:.1f}-{s.end:.1f}] {s.text}" for s in transcript.segments]
    full_text = " ".join(s.text for s in transcript.segments)
    glossary = [f"- {hi} = {en}" for hi, en in GLOSSARY.items() if hi in full_text]
    cue_lines = []
    for c in cues:
        est = f"vision estimate: {c.estimate} (confidence {c.confidence:.2f}; saw: {c.observation})" if c.estimate else "no visual estimate"
        cue_lines.append(f'- at {c.time:.1f}s "{c.phrase}" ({c.kind}) in "{c.context}" -> {est}')
    return (
        f"Video: {transcript.video_id} (language {transcript.language})\n\n"
        "Transcript lines, [start-end] in seconds:\n" + "\n".join(lines) +
        ("\n\nWord meanings (use these, do not guess):\n" + "\n".join(glossary) if glossary else "") +
        "\n\nVague quantity cues found in the speech:\n" + ("\n".join(cue_lines) or "- none") +
        "\n\nWrite the recipe."
    )


_NUMBERS = {"आधा": "1/2", "आधी": "1/2", "aadha": "1/2", "adha": "1/2", "half": "1/2",
            "एक": "1", "ek": "1", "one": "1", "दो": "2", "do": "2", "two": "2",
            "तीन": "3", "teen": "3", "three": "3", "चार": "4", "char": "4", "chaar": "4", "four": "4",
            "पांच": "5", "पाँच": "5", "paanch": "5", "panch": "5", "five": "5"}
_UNITS = {"किलो": "kg", "kilo": "kg", "kg": "kg", "लीटर": "litre", "litre": "litre", "liter": "litre",
          "ग्राम": "g", "gram": "g", "grams": "g", "g": "g", "कप": "cup", "cup": "cup", "cups": "cup",
          "ml": "ml"}


def exact_quantity(raw: str) -> str | None:
    """'एक किलो' -> '1 kg', '500 gram' -> '500 g'. None if the amount isn't a number + clear unit."""
    tokens = normalize(raw).lower().replace(",", " ").split()
    if len(tokens) != 2:
        return None
    num, unit = tokens
    num = _NUMBERS.get(num, num)
    if not re.fullmatch(r"\d+(\.\d+)?|1/2", num) or unit not in _UNITS:
        return None
    return f"{num} {_UNITS[unit]}"


def _matches_cue(ingredient, cue: Cue) -> bool:
    if cue.phrase and cue.phrase.lower() in ingredient.quantity_raw.lower():
        return True
    lo, hi = cue.window
    return any(lo <= t <= hi for t in ingredient.evidence)


def apply_review_gate(recipe: Recipe, cues: list[Cue], threshold: float = REVIEW_THRESHOLD) -> Recipe:
    """Deterministic checks on top of the LLM's own flags. Adds flags, except that an amount she
    said exactly (number + unit) is taken as said and never sent for review."""
    notes = list(recipe.review_notes)
    for ing in recipe.ingredients:
        if ing.reviewed:  # a person who knows the cook already decided; never re-flag
            continue
        exact = exact_quantity(ing.quantity_raw)
        if exact:  # she was precise, so we are too, and there is nothing for the family to check
            ing.quantity_estimate = exact
            ing.confidence = max(ing.confidence, 0.95)
            ing.needs_review = False
            notes = [n for n in notes if not n.startswith(f"{ing.name}:")]
            continue
        reasons = []
        if ing.confidence < threshold:
            reasons.append(f"low confidence ({ing.confidence:.2f})")
        if not ing.evidence:
            reasons.append("not tied to any moment in the video")
        if not ing.quantity_raw and not ing.quantity_estimate:
            reasons.append("no amount given")
        unresolved = [c for c in cues if c.source == "none" and _matches_cue(ing, c)]
        if unresolved:
            reasons.append(f'vague amount "{unresolved[0].phrase}" with no visual check')
        if reasons:
            ing.needs_review = True
            note = f"{ing.name}: " + "; ".join(reasons)
            if note not in notes:
                notes.append(note)
    recipe.review_notes = notes
    return recipe


def needs_review(recipe: Recipe) -> bool:
    return any(i.needs_review for i in recipe.ingredients) or any(s.needs_review for s in recipe.steps)


def to_markdown(recipe: Recipe) -> str:
    def ts(t):
        return "" if t is None else f" _({int(t // 60)}:{int(t % 60):02d})_"

    out = [f"# {recipe.title}", ""]
    if recipe.servings:
        out += [f"Serves: {recipe.servings}", ""]
    out += ["## Ingredients", ""]
    for i in recipe.ingredients:
        amount = i.quantity_estimate or i.quantity_raw or "as needed"
        said = f' (dadi said: "{i.quantity_raw}")' if i.quantity_raw and i.quantity_raw != amount else ""
        flag = " ⚠️ check" if i.needs_review else (" ✓ checked by family" if i.reviewed else "")
        out.append(f"- **{i.name}** — {amount}{said}{flag}")
    out += ["", "## Steps", ""]
    for s in recipe.steps:
        tip = f"\n   - Tip: {s.tip}" if s.tip else ""
        out.append(f"{s.number}. {s.text}{ts(s.start)}{tip}")
    if recipe.review_notes:
        out += ["", "## For the reviewer", ""] + [f"- {n}" for n in recipe.review_notes]
    return "\n".join(out) + "\n"
