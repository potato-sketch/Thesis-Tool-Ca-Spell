"""ERROR CORRECTION MODULE: known Taglish spelling variants from the Taglish corpus.

The Taglish corpus (https://github.com/Ccseashell/taglish-corpus, variant_map.csv) maps
non-standard spellings found in the collected sentences to their KWF-standardized corpus entry:
"nagreply" -> "nag-reply", "kinancel" -> "ni-cancel", "nag-backup" -> "nag-back up". When a flagged word is one of these
spellings, its standardized entry is added to the correction candidates if it is within the
study's edit distance threshold (at most two edits, like every candidate): "nagreply" ->
"nag-reply" (1 edit) is added, "kinancel" -> "ni-cancel" (3 edits) is not. The candidate is
ranked by the Final Candidate Score like every other candidate.

The map is imported with scripts/import_taglish_compounds.py into data/corpus/taglish_variants.csv.
"""

import csv
from pathlib import Path

from preprocessing.lexicon import is_phrase, is_word, normalize

VARIANTS_PATH = Path(__file__).resolve().parent.parent / "data" / "corpus" / "taglish_variants.csv"
SOURCE, ENTRY = "source_form", "corpus_entry"


def load_variants(path=VARIANTS_PATH):
    """{normalized non-standard spelling: standardized entry}, or {} when there is no map yet."""
    path = Path(path)
    if not path.exists():
        return {}
    variants = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(line for line in handle if not line.startswith("#")):
            source = normalize((row.get(SOURCE) or "").strip())
            entry = normalize((row.get(ENTRY) or "").strip())
            if is_word(source) and (is_word(entry) or is_phrase(entry)) and source != entry:
                variants[source] = entry
    return variants
