"""PREPROCESSING / ERROR CORRECTION: the Taglish corpus.

Imports the KWF-reviewed Taglish corpus (https://github.com/Ccseashell/taglish-corpus, branch
kwf-revamp) into five files:

    data/wordlists/taglish.txt              taglish_tokens.txt: every standardized Taglish word
                                            ("nag-submit", "ni-try"). The Lexicon loads it beside
                                            english.txt and tagalog.txt, for dictionary look-up and
                                            as correction candidates.
    data/wordlists/taglish_phrases.txt      the entries of taglish_corpus.txt the validators wrote as
                                            two words, English phrasal verbs such as "nag-back up"
                                            and "mag-log in". Written as one word ("nag-backup",
                                            "maglogin") they are errors (error_detection/detector.py).
    data/corpus/taglish_variants.csv        variant_map.csv: spellings that needed fixing and their
                                            entry ("nagreply" -> "nag-reply", "nag-backup" ->
                                            "nag-back up"), for correction
                                            (error_correction/taglish_variants.py).
    data/corpus/correct_taglish.txt         taglish_sentences.txt: the gold-standard sentences of the
                                            60% Correct Taglish Corpus partition, one per line, for
                                            the frequency profile (scripts/build_corpus_profile.py).
    data/corpus/correct_taglish_sources.tsv taglish_sentences.csv: the sentence ID of each line and
                                            whether it is the validators' revision or the original.

taglish.txt holds Taglish words only, so a phrasal entry ("ni-back up") is cut to its Taglish word
("ni-back") there, the way taglish_tokens.txt does. Entries that are not words of letters
("na-Ctrl+S", "nag-Q&A") are skipped and listed. Run from the backend folder, then rebuild the corpus
profile and restart the API:

    python scripts/import_taglish_compounds.py [taglish-corpus folder, or base URL of a branch]
    python scripts/build_corpus_profile.py

With no argument the files are read from the kwf-revamp branch on GitHub.
"""

import csv
import io
import sys
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from error_correction.frequency_profile import CORPUS_DIR, CORPUS_PATH  # noqa: E402
from error_correction.taglish_variants import ENTRY, SOURCE, VARIANTS_PATH  # noqa: E402
from preprocessing.lexicon import PHRASES_PATH, WORDLIST_DIR, is_phrase, is_word, normalize  # noqa: E402

DEFAULT_SOURCE = "https://raw.githubusercontent.com/Ccseashell/taglish-corpus/kwf-revamp"
TOKENS_FILE, CORPUS_FILE, VARIANTS_FILE = "taglish_tokens.txt", "taglish_corpus.txt", "variant_map.csv"
SENTENCES_FILE, SENTENCE_TABLE_FILE = "taglish_sentences.txt", "taglish_sentences.csv"
WORDLIST_PATH = WORDLIST_DIR / "taglish.txt"
SENTENCES_PATH = CORPUS_PATH
SENTENCE_SOURCES_PATH = CORPUS_DIR / "correct_taglish_sources.tsv"
VARIANT_COLUMNS = (SOURCE, ENTRY, "kwf_status", "frequency")


def read(source, name):
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(f"{source.rstrip('/')}/{name}", timeout=60) as response:
            return response.read().decode("utf-8-sig")
    return (Path(source) / name).read_text(encoding="utf-8-sig")


def _entries(text):
    for line in text.splitlines():
        entry = " ".join(line.split())
        if entry and not entry.startswith("#"):
            yield entry


def taglish_word(entry):
    """The Taglish word of an entry: "ni-back up" -> "ni-back"."""
    return entry.strip().split(" ")[0]


def build_words(text):
    """(sorted normalized words, [entries skipped])."""
    words, skipped = set(), []
    for entry in _entries(text):
        word = normalize(taglish_word(entry))
        if is_word(word):
            words.add(word)
        else:
            skipped.append(entry)
    return sorted(words), skipped


def build_phrases(text):
    """(sorted phrasal entries written as two or more words, [entries skipped]): "nag-back up"."""
    phrases, skipped = set(), []
    for entry in _entries(text):
        if " " not in entry:
            continue
        if is_phrase(entry):
            phrases.add(entry)
        else:
            skipped.append(entry)
    return sorted(phrases, key=normalize), skipped


def build_variants(text):
    """(rows to keep, [(spelling, reason)] skipped). A phrasal entry is kept whole ("nag-back up")."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = [column for column in (SOURCE, ENTRY) if column not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"Missing column(s) in {VARIANTS_FILE}: {', '.join(missing)}")
    kept, skipped, seen = [], [], set()
    for row in reader:
        source, entry = row[SOURCE].strip(), " ".join(row[ENTRY].split())
        if not is_word(normalize(source)):
            # e.g. "na bump" (affix written apart): looked up per word.
            skipped.append((source, "the spelling is not a single word"))
        elif not (is_word(normalize(entry)) or is_phrase(entry)):
            skipped.append((source, f'"{entry}" is not made of words of letters'))
        elif normalize(source) == normalize(entry):
            skipped.append((source, "already the standardized entry"))
        elif normalize(source) in seen:
            skipped.append((source, "duplicate"))
        else:
            seen.add(normalize(source))
            kept.append({**{column: (row.get(column) or "").strip() for column in VARIANT_COLUMNS}, ENTRY: entry})
    return kept, skipped


def build_sentences(text, table_text):
    """(sentences, [(sentence ID, gold source, sentence)]) of the gold-standard sentence corpus.

    taglish_sentences.txt decides which sentences are in the corpus; taglish_sentences.csv gives each
    one its ID and whether it is the validators' revision or the original accepted as written."""
    sentences = list(dict.fromkeys(_entries(text)))
    rows = csv.DictReader(io.StringIO(table_text.lstrip("﻿")))
    by_sentence = {}
    for row in rows:
        gold = " ".join((row.get("gold_sentence") or "").split())
        if gold and gold not in by_sentence:
            by_sentence[gold] = (row.get("sentence_id", ""), row.get("gold_source", ""))
    sources = [(*by_sentence.get(sentence, ("", "")), sentence) for sentence in sentences]
    return sentences, sources


def _header(title, files, source):
    return (
        f"# {title}\n"
        f"# Generated {date.today().isoformat()} by scripts/import_taglish_compounds.py from\n"
        f"# {files} of the Taglish corpus ({source}). Fix entries in the corpus and import again.\n"
    )


def write_lines(path, title, files, source, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_header(title, files, source) + "".join(f"{line}\n" for line in lines), encoding="utf-8", newline="\n")


def write_variants(rows, source):
    VARIANTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with VARIANTS_PATH.open("w", encoding="utf-8", newline="") as handle:
        handle.write(
            _header(
                f"Taglish spelling variants: {len(rows)} spellings and their standardized corpus entry.",
                VARIANTS_FILE, source,
            )
        )
        writer = csv.DictWriter(handle, fieldnames=VARIANT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_sentence_sources(sources, source):
    SENTENCE_SOURCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SENTENCE_SOURCES_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(("sentence_id", "gold_source", "sentence"))
        writer.writerows(sources)


def main():
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    source = sys.argv[1] if len(sys.argv) == 2 else DEFAULT_SOURCE

    words, skipped_words = build_words(read(source, TOKENS_FILE))
    phrases, skipped_phrases = build_phrases(read(source, CORPUS_FILE))
    variants, skipped_variants = build_variants(read(source, VARIANTS_FILE))
    sentences, sentence_sources = build_sentences(read(source, SENTENCES_FILE), read(source, SENTENCE_TABLE_FILE))
    for entry in skipped_words + skipped_phrases:
        print(f"  skipped word {entry}: not made of words of letters")
    for spelling, reason in skipped_variants:
        print(f"  skipped variant {spelling}: {reason}")
    if not words:
        sys.exit(f"No words to write, so {WORDLIST_PATH} was not written.")
    if not sentences:
        sys.exit(f"No sentences to write, so {SENTENCES_PATH} was not written.")

    write_lines(WORDLIST_PATH, f"Taglish compound words: {len(words)} entries, one per line.", TOKENS_FILE, source, words)
    write_lines(
        PHRASES_PATH,
        f"Taglish phrasal entries written as two words: {len(phrases)} entries, one per line.",
        CORPUS_FILE, source, phrases,
    )
    write_variants(variants, source)
    write_lines(
        SENTENCES_PATH,
        f"Correct Taglish Corpus: {len(sentences)} gold-standard sentences, one per line.",
        SENTENCES_FILE, source, sentences,
    )
    write_sentence_sources(sentence_sources, source)
    print(f"{len(words)} words -> {WORDLIST_PATH}")
    print(f"{len(phrases)} phrasal entries -> {PHRASES_PATH}")
    print(f"{len(variants)} variants -> {VARIANTS_PATH}")
    print(f"{len(sentences)} sentences -> {SENTENCES_PATH}")
    print("Next: python scripts/build_corpus_profile.py, then restart the API.")


if __name__ == "__main__":
    main()
