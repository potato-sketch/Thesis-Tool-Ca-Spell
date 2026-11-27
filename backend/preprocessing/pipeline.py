"""PREPROCESSING MODULE: Input text -> Tokenization -> Words -> POS Tagging -> UD Parsing.

Runs the pretrained CalamanCy NLP pipeline over the input text.
"""

import warnings
from collections import OrderedDict
from threading import Lock

import calamancy
from spacy.util import compile_infix_regex

from preprocessing.lexicon import Lexicon

# The model's meta.json asks for "spacy>=3.8.3" with no upper bound, which spaCy warns about (W094).
# requirements.txt pins spaCy below 3.9, so the warning does not apply.
warnings.filterwarnings("ignore", message=r"\[W094\]")

# Pretrained CalamanCy NLP pipeline (tokenizer, POS tagger, UD dependency parser).
# Loaded once at startup; the first run downloads the model from Hugging Face and
# later runs use the local cache. The named-entity recognizer is not used by any
# module, so it is not loaded (the extra keyword arguments go to spacy.load()).
try:
    nlp = calamancy.load("tl_calamancy_md", exclude=["ner"])
except Exception as exc:
    raise RuntimeError(
        "Could not load the CalamanCy model 'tl_calamancy_md'. "
        "Check that backend/requirements.txt and backend/requirements-calamancy.txt are "
        "installed and that Hugging Face is reachable on the first run."
    ) from exc

# Tokenization: keep hyphenated words ("nag-submit", "mag-aaral", "isa-isa") as
# one token. The default rule splits them into "nag" / "-" / "submit", which hides
# the whole word from the word lists and confuses the parser. Dashes (–, —, --)
# between words still split.
_HYPHEN_BETWEEN_LETTERS = "(?:-|–|—|--|---|——|~)"
if not any(_HYPHEN_BETWEEN_LETTERS in pattern for pattern in nlp.Defaults.infixes):
    raise RuntimeError("CalamanCy's hyphen tokenizer rule changed; update preprocessing/pipeline.py.")
nlp.tokenizer.infix_finditer = compile_infix_regex(
    [
        pattern.replace(_HYPHEN_BETWEEN_LETTERS, "(?:–|—|--|---|——|~)")
        for pattern in nlp.Defaults.infixes
    ]
).finditer

# Automaton representation of the English and Tagalog word lists.
lexicon = Lexicon()


class _DocCache:
    """Most recently used parses, keyed by text. Parsing is the slowest step, and the same texts come
    back often: the input is parsed again when the user clicks a word, and the candidate sentences of
    a word are the same every time its suggestions are asked for. Thread-safe, as FastAPI runs the
    endpoints in a thread pool."""

    def __init__(self, size):
        self.size = size
        self.docs = OrderedDict()
        self.lock = Lock()

    def get(self, text):
        with self.lock:
            doc = self.docs.get(text)
            if doc is not None:
                self.docs.move_to_end(text)
            return doc

    def put(self, text, doc):
        with self.lock:
            self.docs[text] = doc
            self.docs.move_to_end(text)
            while len(self.docs) > self.size:
                self.docs.popitem(last=False)


# One parse at a time: FastAPI runs requests in a thread pool (the web app checks the text while a
# word's suggestions are being found), and a spaCy pipeline is not guaranteed to be thread-safe (its
# tokenizer keeps a shared cache). Parsing is CPU-bound, so this costs little.
_parse_lock = Lock()

_input_cache = _DocCache(64)
_ranking_cache = _DocCache(4096)
# Lemmas are only shown for the input text; no score uses them, so candidate sentences skip the
# lemmatizer. POS tags, morphology and dependencies come out the same without it.
_RANKING_DISABLED = [name for name in ("trainable_lemmatizer",) if name in nlp.pipe_names]


def preprocess(text):
    """Tokenize, POS-tag and UD-parse the text; returns the spaCy Doc."""
    doc = _input_cache.get(text)
    if doc is None:
        with _parse_lock:
            doc = nlp(text)
        _input_cache.put(text, doc)
    return doc


def preprocess_many(texts):
    """Same as preprocess() for several texts, batched."""
    with _parse_lock:
        return list(nlp.pipe(texts))


def parse_for_ranking(texts):
    """preprocess_many() for the Context-Based Candidate Ranking: reuses earlier parses of the same
    sentence and skips the lemmatizer, which no score uses."""
    texts = list(texts)
    docs = {text: _ranking_cache.get(text) for text in texts}
    missing = [text for text in dict.fromkeys(texts) if docs[text] is None]
    if missing:
        with _parse_lock:
            parsed = list(nlp.pipe(missing, disable=_RANKING_DISABLED))
        for text, doc in zip(missing, parsed):
            _ranking_cache.put(text, doc)
            docs[text] = doc
    return [docs[text] for text in texts]


def token_features(token):
    return {
        "index": token.i,
        "text": token.text,
        "lemma": token.lemma_,
        "pos": token.pos_,  # POS tagging
        "morph": str(token.morph),  # e.g. "Aspect=Perf|Mood=Ind|Voice=Act"
        "dependency": token.dep_,  # UD parsing
        "head": token.head.text,
        "head_index": token.head.i,
        "start": token.idx,
        "end": token.idx + len(token.text),
        "languages": lexicon.lookup(token.text),
    }
