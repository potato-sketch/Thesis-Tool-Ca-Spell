import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

spec = importlib.util.spec_from_file_location("import_taglish_compounds", BACKEND / "scripts" / "import_taglish_compounds.py")
compounds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compounds)

TOKENS = "nag-submit\nni-back\nNag-GCash\nna-Ctrl+S\nnag-submit\n"
CORPUS = "nag-submit\nni-back up\nnag-My Day\nna-Ctrl+S now\nnag-submit\n"
SENTENCES = "Na-try mo na ba?\nNag-submit ako kahapon.\n"
SENTENCE_TABLE = (
    "\ufeffsentence_id,gold_sentence,gold_source,original_sentence\n"
    "S0001,Na-try mo na ba?,validator revision,Natry mo na ba?\n"
    "S0002,Nag-submit ako kahapon.,original (accepted as written),Nag-submit ako kahapon.\n"
    "S0003,Pending pa ito.,validator revision,Pending pa ito\n"
)
VARIANTS = (
    "﻿source_form,corpus_entry,kwf_status,frequency,kwf_basis\n"
    "nagsubmit,nag-submit,Needs Standardization,2,KWF 11.3\n"
    "binack,ni-back up,Non-Standard / Informal,1,convention\n"
    "na bump,na-bump,Needs Standardization,1,KWF 11.3\n"
    "nagq,nag-Q&A,Needs Standardization,1,KWF 11.3\n"
    "nag-submit,nag-submit,Standard (KWF-Compliant),1,KWF 11.3\n"
)


class ImportTaglishCompoundsTest(unittest.TestCase):
    def test_words_are_normalized_deduplicated_and_cut_to_the_taglish_word(self):
        words, skipped = compounds.build_words(TOKENS + "nag-dark mode\n")
        self.assertIn("nag-dark", words)  # "nag-dark mode" -> its Taglish word
        self.assertIn("nag-gcash", words)
        self.assertEqual(words.count("nag-submit"), 1)
        self.assertEqual(skipped, ["na-Ctrl+S"])

    def test_variants(self):
        kept, skipped = compounds.build_variants(VARIANTS)
        self.assertEqual(
            [(row["source_form"], row["corpus_entry"]) for row in kept],
            [("nagsubmit", "nag-submit"), ("binack", "ni-back up")],  # phrasal entry kept whole
        )
        reasons = dict(skipped)
        self.assertEqual(reasons["na bump"], "the spelling is not a single word")
        self.assertIn("not made of words of letters", reasons["nagq"])
        self.assertEqual(reasons["nag-submit"], "already the standardized entry")

    def test_phrasal_entries(self):
        phrases, skipped = compounds.build_phrases(CORPUS)
        self.assertEqual(phrases, ["nag-My Day", "ni-back up"])
        self.assertEqual(skipped, ["na-Ctrl+S now"])

    def test_sentences_with_their_ids(self):
        sentences, sources = compounds.build_sentences(SENTENCES, SENTENCE_TABLE)
        self.assertEqual(sentences, ["Na-try mo na ba?", "Nag-submit ako kahapon."])
        self.assertEqual(
            sources,
            [
                ("S0001", "validator revision", "Na-try mo na ba?"),
                ("S0002", "original (accepted as written)", "Nag-submit ako kahapon."),
            ],
        )

    def test_import_from_a_folder_writes_every_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source, out = Path(folder) / "corpus", Path(folder) / "out"
            source.mkdir()
            (source / "taglish_tokens.txt").write_text(TOKENS, encoding="utf-8")
            (source / "taglish_corpus.txt").write_text(CORPUS, encoding="utf-8")
            (source / "variant_map.csv").write_text(VARIANTS, encoding="utf-8")
            (source / "taglish_sentences.txt").write_text(SENTENCES, encoding="utf-8")
            (source / "taglish_sentences.csv").write_text(SENTENCE_TABLE, encoding="utf-8")
            with mock.patch.object(compounds, "WORDLIST_PATH", out / "taglish.txt"), \
                 mock.patch.object(compounds, "PHRASES_PATH", out / "taglish_phrases.txt"), \
                 mock.patch.object(compounds, "VARIANTS_PATH", out / "taglish_variants.csv"), \
                 mock.patch.object(compounds, "SENTENCES_PATH", out / "correct_taglish.txt"), \
                 mock.patch.object(compounds, "SENTENCE_SOURCES_PATH", out / "correct_taglish_sources.tsv"), \
                 mock.patch.object(sys, "argv", ["import", str(source)]):
                compounds.main()

            def lines(name):
                text = (out / name).read_text(encoding="utf-8")
                return [line for line in text.splitlines() if not line.startswith("#")]

            self.assertEqual(lines("taglish.txt"), ["nag-gcash", "nag-submit", "ni-back"])
            self.assertEqual(lines("taglish_phrases.txt"), ["nag-My Day", "ni-back up"])
            self.assertIn("binack,ni-back up,Non-Standard / Informal,1", lines("taglish_variants.csv"))
            self.assertEqual(lines("correct_taglish.txt"), ["Na-try mo na ba?", "Nag-submit ako kahapon."])
            self.assertEqual(lines("correct_taglish_sources.tsv")[1], "S0001\tvalidator revision\tNa-try mo na ba?")


if __name__ == "__main__":
    unittest.main()
