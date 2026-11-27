"""ERROR CORRECTION MODULE: Candidate generation.

Collects every valid word of the English and Tagalog word lists that is within
the edit distance threshold of the misspelled word. Nothing is decided here: the
candidates still have to be ranked by context.
"""

from dataclasses import dataclass
from functools import lru_cache

from error_correction.edit_distance import search
from preprocessing.lexicon import normalize


@lru_cache(maxsize=8192)
def _search(automaton, word):
    """search() remembered per word list and word: the same misspelling is looked up again when its
    suggestions are asked for again. The returned dict is shared, so callers must not change it."""
    return search(automaton, word)


@dataclass(frozen=True)
class Candidate:
    word: str
    distance: int
    languages: tuple = ()


def generate_candidates(word, automata, limit=None):
    """`automata` maps a language name to its word-list automaton. Returns all valid words within
    the edit distance threshold (the study's candidate set), closest first; `limit` keeps only the
    closest ones and is not used by the system."""
    target = normalize(word)
    found = {}
    for language, automaton in automata.items():
        for candidate, distance in _search(automaton, target).items():
            if distance == 0:
                continue
            _, languages = found.get(candidate, (distance, ()))
            found[candidate] = (distance, languages + (language,))

    candidates = [Candidate(word, distance, languages) for word, (distance, languages) in found.items()]
    # Closest first; then words that keep the first letter, which is rarely the typo.
    candidates.sort(key=lambda c: (c.distance, c.word[:1] != target[:1], abs(len(c.word) - len(target)), c.word))
    return candidates[:limit]
