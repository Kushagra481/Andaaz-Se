"""Data contracts shared by every pipeline step. See docs/DESIGN.md section 4."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema


class Word(BaseModel):
    text: str
    start: float
    end: float
    confidence: float = 1.0
    language: Optional[str] = None


class Segment(BaseModel):
    id: int
    start: float
    end: float
    text: str
    confidence: float
    words: list[Word] = Field(default_factory=list, exclude=True)


class Transcript(BaseModel):
    video_id: str
    language: str = "hi-IN"
    segments: list[Segment]


class Cue(BaseModel):
    """A vague quantity phrase spoken in the video, plus what we estimated it means."""

    id: int
    segment_id: int
    phrase: str
    kind: str
    time: float
    window: tuple[float, float]
    context: str
    estimate: Optional[str] = None
    confidence: float = 0.0
    observation: Optional[str] = None
    source: str = "none"  # "vision" | "llm" | "reviewer" | "none"


# ---- Recipe: this is also the structured-output schema given to the LLM ----


class Ingredient(BaseModel):
    name: str = Field(description="Ingredient name in English, with the Hindi name in brackets if spoken, e.g. 'Carrots (gajar)'")
    quantity_raw: str = Field(default="", description="The quantity exactly as the cook said it, e.g. 'थोड़ा सा' or '1 kilo'. Empty if never said.")
    quantity_estimate: str = Field(default="", description="Best plain-language estimate for a beginner, e.g. '1-2 tbsp'. Use a range when unsure.")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0, description="How sure the estimate is, 0 to 1")
    needs_review: bool = Field(default=False, description="True if a human should check this item")
    evidence: list[float] = Field(default_factory=list, description="Video timestamps in seconds where this ingredient is mentioned")
    # Set by the review page, never by the LLM (hidden from the structured-output schema).
    reviewed: SkipJsonSchema[bool] = False
    reviewer_note: SkipJsonSchema[str] = ""
    original_estimate: SkipJsonSchema[str] = ""  # our guess before a reviewer changed it


class Step(BaseModel):
    number: int
    text: str = Field(description="One clear instruction for a beginner, in English")
    start: Optional[float] = Field(default=None, description="Video time in seconds where this step starts")
    end: Optional[float] = Field(default=None, description="Video time in seconds where this step ends")
    tip: str = Field(default="", description="Optional tip from the cook, e.g. how to tell when it is done")
    needs_review: bool = False


class Recipe(BaseModel):
    """A beginner-friendly recipe reconstructed from a cooking video."""

    title: str
    servings: str = ""
    ingredients: list[Ingredient]
    steps: list[Step]
    review_notes: list[str] = Field(default_factory=list, description="Short notes on anything a reviewer should check")
