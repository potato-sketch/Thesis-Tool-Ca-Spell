"""PREPROCESSING MODULE: Linguistic Resources Preparation.

Loads the English and Tagalog word lists, plus the optional list of validated
Taglish compound words (scripts/import_taglish_compounds.py), and keeps their
automaton representation for lookups. The Taglish corpus's phrasal entries, written
as two words ("nag-back up"), are kept apart in taglish_phrases.txt, indexed by the
ways they are run together ("nag-backup", "nag-back-up", "nagbackup").
"""

import logging
import re
import unicodedata
from pathlib import Path

from preprocessing.automaton import WordAutomaton

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WORDLIST_DIR = DATA_DIR / "wordlists"
AUTOMATON_DIR = DATA_DIR / "automata"
LANGUAGES = ("english", "tagalog", "taglish")
OPTIONAL = {"taglish"}  # validated compounds such as "nag-download"; absent until imported
PHRASES_PATH = WORDLIST_DIR / "taglish_phrases.txt"

# Stress/pronunciation marks used by dictionaries (e.g. KWF's "kaín") but not in
# everyday writing. The tilde is kept because "ñ" is its own letter in Filipino.
_STRESS_MARKS = {"̀", "́", "̂"}  # grave, acute, circumflex
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'"})
_WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*")


def normalize(word):
    """Canonical form used both when encoding word lists and when looking up tokens."""
    decomposed = unicodedata.normalize("NFD", word.translate(_APOSTROPHES).casefold())
    stripped = "".join(char for char in decomposed if char not in _STRESS_MARKS)
    return unicodedata.normalize("NFC", stripped)


def is_word(text):
    """True for single words made of letters, optionally joined by - or '."""
    return _WORD.fullmatch(text) is not None


def is_phrase(text):
    """True for two or more words separated by single spaces: "nag-back up", "nag-My Day"."""
    parts = text.split(" ")
    return len(parts) > 1 and all(is_word(normalize(part)) for part in parts)


def run_together_forms(phrase):
    """The ways a phrasal entry is written as one word: "nag-back up" -> "nag-backup",
    "nag-back-up", "nagbackup"."""
    word = normalize(phrase)
    return {word.replace(" ", ""), word.replace(" ", "-"), word.replace(" ", "").replace("-", "")}


def read_phrases(path=PHRASES_PATH):
    """{run-together form: phrasal entry}, or {} when there is no phrase list yet."""
    path = Path(path)
    if not path.exists():
        return {}
    phrases = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            entry = " ".join(line.split())
            if entry and not entry.startswith("#") and is_phrase(entry):
                for form in run_together_forms(entry):
                    phrases.setdefault(form, entry)
    return phrases


def read_wordlist(path):
    words = set()
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            entry = line.strip()
            if entry and not entry.startswith("#"):
                word = normalize(entry)
                if is_word(word):
                    words.add(word)
    return words


def _load_automaton(language):
    wordlist = WORDLIST_DIR / f"{language}.txt"
    cached = AUTOMATON_DIR / f"{language}.dfa"

    if not wordlist.exists():
        if language in OPTIONAL:
            logger.info("No %s word list at %s; skipping it.", language, wordlist)
        else:
            logger.warning("No %s word list at %s; every lookup will miss.", language, wordlist)
        return WordAutomaton.from_words([])

    # Rebuild only when the word list changed since the automaton was encoded.
    if cached.exists() and cached.stat().st_mtime >= wordlist.stat().st_mtime:
        return WordAutomaton.load(cached)

    automaton = WordAutomaton.from_words(read_wordlist(wordlist))
    automaton.save(cached)
    logger.info("Encoded %s automaton: %s", language, automaton.stats())
    return automaton


class Lexicon:
    def __init__(self):
        self.automata = {language: _load_automaton(language) for language in LANGUAGES}
        self.phrases = read_phrases()

    def lookup(self, token):
        """Word lists that contain the token, e.g. ["tagalog"], or ["taglish"] for a listed compound."""
        word = normalize(token)
        return [language for language, automaton in self.automata.items() if word in automaton]

    def phrase_for(self, token):
        """The phrasal entry the token runs together ("nag-backup" -> "nag-back up"), or None."""
        return self.phrases.get(normalize(token))

    def stats(self):
        return {
            **{language: automaton.stats() for language, automaton in self.automata.items()},
            "taglish_phrases": len(set(self.phrases.values())),
        }
