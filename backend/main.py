from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from error_correction.corrector import correct_errors
from error_correction.final_scoring import scoring_weights
from error_correction.frequency_profile import FrequencyProfile
from error_correction.taglish_variants import load_variants
from error_detection.detector import detect_errors
from preprocessing.input_limit import MAX_WORDS, check_word_limit
from preprocessing.pipeline import lexicon, parse_for_ranking, preprocess, token_features


app = FastAPI(title="Ca-Spell API")

# None until backend/scripts/build_corpus_profile.py has built it from the Correct Taglish Corpus.
corpus_profile = FrequencyProfile.load()
# {} until backend/scripts/import_taglish_compounds.py has imported the Taglish corpus.
taglish_variants = load_variants()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_origin_regex=r"(https?://(localhost|127\.0\.0\.1)(:\d+)?|(chrome|moz)-extension://[\w-]+)",
    allow_methods=["POST"],
    allow_headers=["*"],
)


# Inputs are limited to MAX_WORDS (500) words; max_length is only a guard against huge requests.
class CheckRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000)

    @field_validator("text")
    @classmethod
    def within_word_limit(cls, text):
        return check_word_limit(text)


class SuggestRequest(CheckRequest):
    start: int = Field(ge=0)
    end: int = Field(gt=0)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "lexicon": lexicon.stats(),
        "corpus_sentences": corpus_profile.sentences if corpus_profile else 0,
        "taglish_variants": len(taglish_variants),
        "max_words": MAX_WORDS,
    }


# Finding suggestions is by far the slowest step (it ranks every candidate in context), so the
# web app and the live checker ask for the misspelled words first (/api/detect) and for suggestions
# only for the one word the user clicks (/api/suggest). /api/check does everything at once; the web
# app uses it for the sentence analysis.
@app.post("/api/detect")
def detect_text(request: CheckRequest):
    doc = preprocess(request.text)
    detections, errors = detect_errors(doc, lexicon)
    return {
        "tokens": [{**token_features(token), **detections[token.i]} for token in doc],
        "errors": errors,
        "weights": scoring_weights(corpus_profile is not None),
    }


@app.post("/api/suggest")
def suggest_for_word(request: SuggestRequest):
    doc = preprocess(request.text)
    detections, errors = detect_errors(doc, lexicon)
    target = [error for error in errors if error["start"] == request.start and error["end"] == request.end]
    if not target:
        return {"suggestions": []}
    suggestions = correct_errors(
        doc, detections, target, lexicon, parse_for_ranking, profile=corpus_profile, variants=taglish_variants
    )
    return {"suggestions": suggestions.get(target[0]["index"], [])}


@app.post("/api/check")
def check_text(request: CheckRequest):
    doc = preprocess(request.text)
    detections, errors = detect_errors(doc, lexicon)
    suggestions = correct_errors(
        doc, detections, errors, lexicon, parse_for_ranking, profile=corpus_profile, variants=taglish_variants
    )
    return {
        "tokens": [{**token_features(token), **detections[token.i]} for token in doc],
        "errors": [{**error, "suggestions": suggestions.get(error["index"], [])} for error in errors],
        "weights": scoring_weights(corpus_profile is not None),
    }


# Serve the built front-end (npm run build) so the desktop hotkey helper can open it at http://127.0.0.1:8000/.
_dist = Path(__file__).resolve().parent.parent / "dist"
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="web")
