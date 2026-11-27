"""ERROR DETECTION MODULE: Code-switching & compound word checking.

Runs on tokens that failed the dictionary look-up. Decides whether the token is
a legitimate affixed (Tagalog or Taglish) or compound word, and if not, which
part holds the error so the Error Correction Module knows what to fix:

  Hyphen-based splitting     tokens with a hyphen: "na-strwss", "commrnt-an"
  Affix boundary detection   tokens without one:   "nastrwss", "commrntan"

It also checks Taglish compounds written as two words against the Taglish corpus
("mag save" -> "mag-save", spaced_compound) and English -ed forms after nag-/na-
("nag-submitted" -> "nag-submit").
"""

from dataclasses import dataclass, field, replace

from error_detection.morphology import (
    CONTRACTION_HYPHENS,
    HYPHEN_ONLY_PREFIXES,
    PREFIXES,
    SUFFIXES,
    MIN_ROOT_LENGTH,
    hyphen_positions,
    hyphen_rules,
    is_affix_chunk,
    is_misspelled_prefix,
    linker_bases,
    past_prefix_base,
    readings,
    repeated_word_prefix,
    with_hyphens,
)
from error_correction.edit_distance import search
from preprocessing.lexicon import is_word, normalize


@dataclass
class WordCheck:
    valid: bool
    method: str  # "dictionary", "compound", "hyphen_splitting", "affix_boundary"
    error_type: str | None = None  # "spelling", "hyphenation", "verb_form" or "spacing"
    error_part: str | None = None  # "word", "root" or "affix"
    analysis: dict = field(default_factory=dict)
    expected: str | None = None  # correctly hyphenated form, for hyphenation errors

    def as_dict(self):
        return {
            "valid": self.valid,
            "method": self.method,
            "error_type": self.error_type,
            "error_part": self.error_part,
            "analysis": self.analysis,
            "expected": self.expected,
        }


def check_code_switching(text, lexicon):
    result = _check(text, lexicon)
    if result.valid:
        return result

    # Linker -ng and contractions 'y/'t attach to any word ("magandang",
    # "aming", "ako'y"), so the word lists rarely contain these forms.
    for base in linker_bases(text):
        if lexicon.lookup(base):
            return WordCheck(True, "dictionary", analysis={"base": base, "linker": text[len(base):]})
        base_result = _check(base, lexicon)
        if base_result.valid and not _english_ing_misread(text, base_result):
            base_result.analysis = {**base_result.analysis, "linker": text[len(base):]}
            return base_result
    return result


def _english_ing_misread(text, base_result):
    """True when an English -ing word would be read as root + -in + linker -g: "swiming" is not
    swim + -in + g but a misspelled "swimming". Tagalog roots keep the reading ("basahing")."""
    analysis = base_result.analysis
    languages = analysis.get("root_languages", [])
    return (
        normalize(text).endswith("ing")
        and analysis.get("suffix") in ("in", "hin")
        and "english" in languages
        and "tagalog" not in languages
    )


def _check(text, lexicon):
    if "-" in text:
        return hyphen_based_splitting(text, lexicon)
    return affix_boundary_detection(text, lexicon)


def hyphen_based_splitting(text, lexicon):
    parts = text.split("-")

    # H4: a contraction is not a repeated word ("iba't-iba" -> "iba't iba").
    contraction = CONTRACTION_HYPHENS.get(normalize(text))
    if contraction:
        expected = text[0] + contraction[1:] if text[:1].isupper() else contraction
        return WordCheck(
            False, "hyphen_splitting", "hyphenation", "word", {"kwf_rule": "H4"}, expected=expected
        )

    result = _best_segmentation(text, lexicon, method="hyphen_splitting")
    if result and result.valid:
        return result

    special = _kwf_hyphenated(parts, lexicon)
    if special:
        return special

    # Compounds and reduplicated words: "bahay-kubo", "isa-isa", "araw-araw".
    # Not when the first part is a prefix or one edit from a prefix: "nag-kain" is
    # an affixed word with an unnecessary hyphen and "nga-submit" a misspelled
    # "nag-submit", even though "nag" and "nga" are also in the word lists.
    if all(lexicon.lookup(part) for part in parts):
        first = normalize(parts[0])
        repeated = len({normalize(part) for part in parts}) == 1
        if repeated or not (first in PREFIXES or is_misspelled_prefix(first)):
            return WordCheck(valid=True, method="compound", analysis={"parts": parts})

    if result:
        return result

    # No valid reading: use the hyphens to tell affix from root.
    # "na-strwss" -> affix "na", root "strwss"; "commrnt-an" -> root "commrnt", suffix "an".
    suffix = ""
    if normalize(parts[-1]) in SUFFIXES:
        suffix, parts = parts[-1], parts[:-1]
    root, affix = parts[-1], "-".join(parts[:-1])
    analysis = {"affix": affix, "root": root, "suffix": suffix}

    root_known = bool(lexicon.lookup(root))
    affix_ok = is_affix_chunk(normalize(affix)) if affix else True
    if root_known and is_misspelled_prefix(normalize(affix)):
        error_part = "affix"  # "nagg-submit"
    elif affix_ok and not root_known:
        error_part = "root"  # "na-strwss", "ma-detete", "commrnt-an"
    else:
        error_part = "word"
    return WordCheck(False, "hyphen_splitting", "spelling", error_part, analysis)


def _kwf_hyphenated(parts, lexicon):
    """Hyphenated words the affix readings miss: repeated words (H4), words after de-, di- or
    kontra- (H5) and a prefix before a proper noun not in the word lists (H2)."""
    first = normalize(parts[0])

    if len(parts) == 2:
        prefix = repeated_word_prefix(parts[0], parts[1], lexicon.lookup)
        if prefix is not None:  # pali-palito, pabalik-balik, suntok-suntukan
            return WordCheck(True, "compound", analysis={"parts": parts, "prefix": prefix, "kwf_rule": "H4"})

    rest = "-".join(parts[1:])
    proper_noun = rest[:1].isupper() and rest.replace("-", "").isalpha()

    if first in HYPHEN_ONLY_PREFIXES and rest:  # de-lata, di-mahipo, kontra-Marxismo
        if proper_noun or lexicon.lookup(rest) or _check(rest, lexicon).valid:
            return WordCheck(
                True, "hyphen_splitting", analysis={"prefix": parts[0], "root": rest, "kwf_rule": "H5"}
            )

    if len(parts) == 2 and first in PREFIXES and proper_noun:  # naka-Gucci, pa-Mandaluyong
        return WordCheck(
            True, "hyphen_splitting",
            analysis={"prefix": parts[0], "root": rest, "root_languages": [], "kwf_rule": "H2"},
        )
    return None


def affix_boundary_detection(text, lexicon):
    result = _best_segmentation(text, lexicon, method="affix_boundary")
    if result:
        return result

    word = normalize(text)

    # Known word after a near-miss prefix: the affix is misspelled ("naggsubmit").
    for cut in range(1, min(8, len(word) - MIN_ROOT_LENGTH) + 1):
        chunk, rest = word[:cut], word[cut:]
        if lexicon.lookup(rest) and is_misspelled_prefix(chunk):
            return WordCheck(
                False, "affix_boundary", "spelling", "affix",
                {"affix": text[:cut], "root": text[cut:], "suffix": ""},
            )

    # Valid affixes around an unknown root: the root is misspelled ("nastrwss", "commrntan").
    best = None
    for prefix in ("",) + PREFIXES:
        for suffix in ("",) + SUFFIXES:
            if not (prefix or suffix):
                continue
            if not (word.startswith(prefix) and word.endswith(suffix)):
                continue
            root_end = len(word) - len(suffix)
            if root_end - len(prefix) < MIN_ROOT_LENGTH:
                continue
            affix_length = len(prefix) + len(suffix)
            if best is None or affix_length > best[0]:
                best = (affix_length, prefix, suffix, root_end)
    if best:
        _, prefix, suffix, root_end = best
        return WordCheck(
            False, "affix_boundary", "spelling", "root",
            {
                "affix": text[: len(prefix)],
                "root": text[len(prefix) : root_end],
                "suffix": text[root_end:],
            },
        )

    return WordCheck(False, "affix_boundary", "spelling", "word")


def _best_segmentation(text, lexicon, method):
    """Pick the affixed reading that best fits the hyphens the writer used."""
    letters = text.replace("-", "")
    hyphens = hyphen_positions(text)

    best = None
    for segmentation in readings(text, lexicon.lookup):
        proper_noun = letters[segmentation.root_start : segmentation.root_start + 1].isupper()
        required, optional = hyphen_rules(segmentation, proper_noun_root=proper_noun)
        missing = required - hyphens
        extra = hyphens - required - optional
        rank = (len(missing) + len(extra), -len(segmentation.root))
        if best is None or rank < best[0]:
            best = (rank, segmentation, missing, extra, required, optional)

    if best is None:
        return None
    _, segmentation, missing, extra, required, optional = best

    expected = with_hyphens(letters, required | (hyphens & optional))
    # An -ed form the Taglish corpus lists is kept ("na-bored", "na-tired").
    base = past_prefix_base(segmentation, lexicon.lookup)
    if base is not None and "taglish" not in lexicon.lookup(expected):
        return _past_form_error(letters, hyphens, segmentation, base, method)

    if not (missing or extra):
        return WordCheck(True, method, analysis=segmentation.as_dict())
    return WordCheck(
        False, method, "hyphenation", "affix", segmentation.as_dict(), expected=expected
    )


def _past_form_error(letters, hyphens, segmentation, base, method):
    """nag-/na- + an English -ed form: the expected word has the root's base form, hyphenated by
    H1-H2 ("nagsubmitted" -> "nag-submit")."""
    root_text = letters[segmentation.root_start :]
    if root_text.isupper() and len(root_text) > 1:
        base_text = base.upper()
    elif root_text[:1].isupper():
        base_text = base[:1].upper() + base[1:]
    else:
        base_text = base
    fixed_letters = letters[: segmentation.root_start] + base_text
    fixed = replace(segmentation, word=normalize(fixed_letters), root=base)
    required, optional = hyphen_rules(fixed, proper_noun_root=base_text[:1].isupper())
    expected = with_hyphens(fixed_letters, required | (hyphens & optional))
    analysis = {**segmentation.as_dict(), "base_form": base, "rule": "past_prefix_base_form"}
    return WordCheck(False, method, "verb_form", "root", analysis, expected=expected)


def spaced_compound(first, second, lexicon):
    """The Taglish compound of the Taglish corpus that an affix and a word written apart make, or
    None: "mag save" -> "mag-save", "nagsu submit" -> "nagsu-submit". Only words listed in the
    corpus (taglish.txt) count, so "na" (already) or "pa" (still) before a word is left alone
    unless the joined form is a corpus entry. Capital "I" is the English pronoun ("I save")."""
    if first == "I" or not is_word(normalize(second)):
        return None
    affix = normalize(first)
    if not is_affix_chunk(affix):
        return None
    for joined in (f"{first}-{second}", f"{first}{second}"):
        if "taglish" in lexicon.lookup(joined):
            return joined
    return None


# How far the misspelled word written apart from its affix may be from the corpus entry's root.
MAX_SPACED_ROOT_EDITS = 1


def spaced_compound_corrections(first, second, lexicon):
    """Corpus entries for an affix written apart from a misspelled word, closest first: "pang
    templacte" -> ["pang-template"], "Mag sav" -> ["Mag-save"]. An entry must keep the affix as
    written and its root must be at most MAX_SPACED_ROOT_EDITS edits from the word."""
    if first == "I" or not is_word(normalize(second)):
        return []
    affix = normalize(first)
    taglish = getattr(lexicon, "automata", {}).get("taglish")
    if taglish is None or not is_affix_chunk(affix):
        return []
    found = search(taglish, f"{affix}-{normalize(second)}", max_distance=MAX_SPACED_ROOT_EDITS)
    entries = sorted((distance, entry) for entry, distance in found.items() if entry.startswith(f"{affix}-"))
    capital = first[:1].isupper()
    return [entry[:1].upper() + entry[1:] if capital else entry for _, entry in entries]
