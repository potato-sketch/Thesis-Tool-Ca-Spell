"""ERROR DETECTION MODULE: runs the stages in order and collects error candidates.

    Dictionary look-up
      -> Code-switching & compound word checking   (only tokens not in a word list)
    Taglish corpus compounds                       phrasal entries run together ("nag-backup" ->
                                                   "nag-back up"), compounds written apart
                                                   ("mag save" -> "mag-save")
    Context-Aware Linguistic Annotation            (every token, using POS/UD)
      -> Context Compatibility Analysis

Tokens that fail the spelling checks or the compatibility analysis are error
candidates for the Error Correction Module.
"""

from error_detection.annotation import annotate
from error_detection.code_switching import (
    WordCheck,
    check_code_switching,
    spaced_compound,
    spaced_compound_corrections,
)
from error_detection.compatibility import check_compatibility
from error_detection.dictionary_lookup import dictionary_lookup, is_checkable


def detect_errors(doc, lexicon):
    """Returns ({token index: detection result}, [error candidates])."""
    results = {}
    for token in doc:
        check = None
        phrase = _phrasal_entry(token, lexicon) if is_checkable(token) else None
        if phrase:
            # A phrasal entry of the Taglish corpus run together: "nag-backup" -> "nag-back up".
            check = WordCheck(
                False, "compound", "phrasal_verb", "word",
                {"corpus_entry": phrase, "parts": phrase.split(" ")}, expected=phrase,
            )
        elif is_checkable(token):
            languages = dictionary_lookup(token, lexicon)
            if languages:
                check = WordCheck(valid=True, method="dictionary", analysis={"languages": languages})
            else:
                check = check_code_switching(token.text, lexicon)
        results[token.i] = {"check": check.as_dict() if check else None}

    # Annotation and compatibility run on every token, including correctly spelled
    # ones: "Nag-submit ako bukas." has no misspelling but is still an error.
    annotations = {}
    for token in doc:
        annotation = annotate(token, lexicon)
        results[token.i]["annotation"] = annotation
        if annotation:
            annotations[token.i] = annotation
    conflicts = check_compatibility(doc, annotations)

    for token in doc:
        results[token.i]["context_conflicts"] = conflicts.get(token.i, [])

    # Taglish compounds written as two words ("mag save" -> "mag-save", "pang templacte" ->
    # "pang-template") are one error over both tokens, reported on the first; the parts' own
    # spelling checks no longer apply.
    spaced = _spaced_compounds(doc, lexicon, results)
    for first, (second, entries, misspelled) in spaced.items():
        results[first.i]["check"] = WordCheck(
            False, "compound", "spacing", "root" if misspelled else "word",
            {
                "parts": [first.text, second.text], "corpus_entry": entries[0],
                "corpus_entries": entries, "root_misspelled": misspelled,
            },
            expected=entries[0],
        ).as_dict()
        results[second.i]["part_of"] = first.i

    candidates = []
    for token in doc:
        result = results[token.i]
        if "part_of" in result:
            result["error_candidate"] = False
            continue
        reasons = []
        check = result["check"]
        if check and not check["valid"]:
            reasons.append(check["error_type"])  # "spelling", "hyphenation", "verb_form", "spacing"
            if check["analysis"].get("root_misspelled"):
                reasons.append("spelling")  # "pang templacte": written apart and misspelled
        if result["context_conflicts"]:
            reasons.append("context")
        result["error_candidate"] = bool(reasons)
        if reasons:
            end_token = spaced[token][0] if token in spaced else token
            candidates.append(
                {
                    "index": token.i,
                    "text": doc.text[token.idx : end_token.idx + len(end_token.text)],
                    "start": token.idx,
                    "end": end_token.idx + len(end_token.text),
                    "reasons": reasons,
                }
            )
    return results, candidates


def _phrasal_entry(token, lexicon):
    """The corpus's two-word entry the token runs together, in the token's case, or None."""
    phrase_for = getattr(lexicon, "phrase_for", None)
    phrase = phrase_for(token.text) if phrase_for else None
    if not phrase:
        return None
    return phrase[:1].upper() + phrase[1:] if token.text[:1].isupper() else phrase


def _spaced_compounds(doc, lexicon, results):
    """{first token: (second token, corpus entries, second word misspelled)} for adjacent words
    separated by one space: the joined words are a corpus entry, or the second word is misspelled
    and a corpus entry with the same affix is one edit from it."""
    found = {}
    taken = set()
    for first in doc[:-1]:
        second = doc[first.i + 1]
        if first.i in taken or first.whitespace_ != " " or first.is_punct or second.is_punct:
            continue
        expected = spaced_compound(first.text, second.text, lexicon)
        if expected:
            found[first] = (second, [expected], False)
        else:
            second_check = results[second.i]["check"]
            if not (second_check and not second_check["valid"]):
                continue
            entries = spaced_compound_corrections(first.text, second.text, lexicon)
            if not entries:
                continue
            found[first] = (second, entries, True)
        taken.add(second.i)
    return found
