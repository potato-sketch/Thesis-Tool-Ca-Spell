"""Taglish compound words: aspect of compound prefixes, linker time words, the base form after
nag-/na-, compounds written as two words, and the order of tied suggestions."""

import sys
import tempfile
import unittest
from pathlib import Path

from spacy.tokens import Doc
from spacy.vocab import Vocab

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from error_correction.candidate_generation import Candidate  # noqa: E402
from error_correction.context_ranking import rank_candidates  # noqa: E402
from error_correction.corrector import correct_errors  # noqa: E402
from error_detection.annotation import annotate  # noqa: E402
from error_detection.code_switching import check_code_switching, spaced_compound  # noqa: E402
from error_detection.detector import detect_errors  # noqa: E402
from preprocessing.automaton import WordAutomaton  # noqa: E402
from error_correction.taglish_variants import load_variants  # noqa: E402
from preprocessing.lexicon import is_phrase, normalize, read_phrases, run_together_forms  # noqa: E402

ENGLISH = {
    "submit", "submitted", "stress", "stressed", "save", "saved", "use", "used", "copy", "copied",
    "check", "print", "feed", "fee", "bore", "bored", "add", "added", "file", "nag", "at", "template", "up", "in",
}
TAGALOG = {"ako", "ka", "mo", "ang", "ng", "na", "bukas", "kahapon", "mamaya", "kanina", "ngayon", "gabi", "umaga"}
TAGLISH = {"mag-save", "nag-submit", "nagsu-submit", "na-bored", "i-save", "pang-template", "nag-back"}
PHRASES = ["nag-back up", "mag-log in"]


class FakeLexicon:
    def __init__(self):
        self.automata = {
            "english": WordAutomaton.from_words(ENGLISH),
            "tagalog": WordAutomaton.from_words(TAGALOG),
            "taglish": WordAutomaton.from_words(TAGLISH),
        }
        self.phrases = {form: phrase for phrase in PHRASES for form in run_together_forms(phrase)}

    def phrase_for(self, token):
        return self.phrases.get(normalize(token))

    def lookup(self, word):
        word = normalize(word)
        return [language for language, automaton in self.automata.items() if word in automaton]


LEXICON = FakeLexicon()


def parse(words, pos, heads, deps, spaces=None):
    return Doc(
        Vocab(), words=words, spaces=spaces, pos=pos, heads=heads, deps=deps, morphs=[""] * len(words)
    )


def check(word):
    return check_code_switching(word, LEXICON)


class CompoundPrefixAspectTest(unittest.TestCase):
    def test_compound_prefixes_keep_the_aspect_of_nag_and_mag(self):
        for word, annotation in [
            ("Magpa-check", "VERB-FUTURE"),
            ("Nagpa-check", "VERB-PAST"),
            ("Nagpa-print", "VERB-PAST"),
            ("Magka-crush", "VERB-FUTURE"),
        ]:
            doc = parse([word], ["VERB"], [0], ["ROOT"])
            self.assertEqual(annotate(doc[0], LEXICON)["annotation"], annotation, word)

    def test_magpa_verb_with_a_past_time_word_is_flagged(self):
        doc = parse(
            ["Magpa-check", "ako", "kahapon"], ["VERB", "PRON", "ADV"], [0, 0, 0], ["ROOT", "nsubj", "advmod"]
        )
        _, errors = detect_errors(doc, LEXICON)
        self.assertEqual([(e["text"], e["reasons"]) for e in errors], [("Magpa-check", ["context"])])


class LinkerTimeWordTest(unittest.TestCase):
    def test_time_words_with_the_linker_are_annotated(self):
        for word, annotation in [("Mamayang", "ADV-FUTURE"), ("Kaninang", "ADV-PAST"), ("ngayong", "ADV-PRESENT")]:
            doc = parse([word], ["ADV"], [0], ["ROOT"])
            self.assertEqual(annotate(doc[0], LEXICON)["annotation"], annotation, word)

    def test_past_taglish_verb_with_mamayang_is_flagged(self):
        # "Mamayang gabi nag-submit ako": mamayang -> gabi -> nag-submit.
        doc = parse(
            ["Mamayang", "gabi", "nag-submit", "ako"], ["ADV", "NOUN", "VERB", "PRON"], [1, 2, 2, 2],
            ["advmod", "obl", "ROOT", "nsubj"],
        )
        _, errors = detect_errors(doc, LEXICON)
        self.assertEqual([(e["text"], e["reasons"]) for e in errors], [("nag-submit", ["context"])])


class PastPrefixBaseFormTest(unittest.TestCase):
    def test_ed_form_after_nag_or_na_is_an_error(self):
        for word, expected in [
            ("nag-submitted", "nag-submit"),
            ("nagsubmitted", "nag-submit"),
            ("na-stressed", "na-stress"),
            ("nastressed", "na-stress"),
            ("nag-saved", "nag-save"),
            ("nag-used", "nag-use"),
            ("nag-copied", "nag-copy"),
            ("nag-added", "nag-add"),
            ("nagsu-submitted", "nagsu-submit"),
            ("Nag-submitted", "Nag-submit"),
        ]:
            result = check(word)
            self.assertFalse(result.valid, word)
            self.assertEqual(result.error_type, "verb_form", word)
            self.assertEqual(result.expected, expected, word)

    def test_base_form_and_other_prefixes_are_not_affected(self):
        for word in ["nag-submit", "na-stress", "nag-feed", "mag-submitted", "i-saved"]:
            self.assertNotEqual(check(word).error_type, "verb_form", word)

    def test_ed_form_listed_in_the_taglish_corpus_is_kept(self):
        self.assertEqual(LEXICON.lookup("na-bored"), ["taglish"])
        result = check("nabored")
        self.assertEqual(result.error_type, "hyphenation")
        self.assertEqual(result.expected, "na-bored")

    def test_correction_offers_the_base_form(self):
        doc = parse(["Nag-submitted", "ako"], ["VERB", "PRON"], [0, 0], ["ROOT", "nsubj"])
        detections, errors = detect_errors(doc, LEXICON)
        self.assertEqual(errors[0]["reasons"], ["verb_form"])
        suggestions = correct_errors(doc, detections, errors, LEXICON, lambda texts: [doc for _ in texts])
        self.assertEqual([s["word"] for s in suggestions[0]], ["Nag-submit"])


class SpacedCompoundTest(unittest.TestCase):
    def test_affix_and_word_that_form_a_corpus_entry(self):
        self.assertEqual(spaced_compound("mag", "save", LEXICON), "mag-save")
        self.assertEqual(spaced_compound("Mag", "save", LEXICON), "Mag-save")
        self.assertEqual(spaced_compound("nagsu", "submit", LEXICON), "nagsu-submit")

    def test_not_a_corpus_entry_or_not_an_affix(self):
        self.assertIsNone(spaced_compound("mag", "check", LEXICON))  # mag-check is not in the corpus
        self.assertIsNone(spaced_compound("ang", "file", LEXICON))
        self.assertIsNone(spaced_compound("I", "save", LEXICON))  # English "I save"

    def test_one_error_over_both_words(self):
        doc = parse(
            ["Mag", "save", "ka", "ng", "file"], ["VERB", "VERB", "PRON", "ADP", "NOUN"], [0, 0, 0, 4, 0],
            ["ROOT", "xcomp", "nsubj", "case", "obj"],
        )
        detections, errors = detect_errors(doc, LEXICON)
        self.assertEqual(
            [(e["text"], e["start"], e["end"], e["reasons"]) for e in errors], [("Mag save", 0, 8, ["spacing"])]
        )
        self.assertEqual(detections[0]["check"]["expected"], "Mag-save")
        self.assertFalse(detections[1]["error_candidate"])

        reparse = lambda texts: [  # noqa: E731
            parse(t.split(), ["VERB", "PRON", "ADP", "NOUN"], [0, 0, 3, 0], ["ROOT", "nsubj", "case", "obj"])
            for t in texts
        ]
        # The original sentence still has two words where the candidate has one.
        parses = lambda texts: [doc] + reparse(texts[1:])  # noqa: E731
        suggestions = correct_errors(doc, detections, errors, LEXICON, parses)
        self.assertEqual(suggestions[0][0]["word"], "Mag-save")
        self.assertEqual(suggestions[0][0]["edit_distance"], 1)

    def test_spaced_compound_with_a_tense_conflict_gets_both_fixes(self):
        doc = parse(
            ["Nag", "submit", "ako", "bukas"], ["VERB", "VERB", "PRON", "ADV"], [0, 0, 0, 0],
            ["ROOT", "xcomp", "nsubj", "advmod"],
        )
        detections, errors = detect_errors(doc, LEXICON)
        self.assertEqual([(e["text"], e["reasons"]) for e in errors], [("Nag submit", ["spacing", "context"])])
        reparse = lambda texts: [doc] + [  # noqa: E731
            parse(t.split(), ["VERB", "PRON", "ADV"], [0, 0, 0], ["ROOT", "nsubj", "advmod"]) for t in texts[1:]
        ]
        suggestions = correct_errors(doc, detections, errors, LEXICON, reparse)
        self.assertEqual([s["word"] for s in suggestions[0]], ["Mag-submit"])

    def test_misspelled_word_written_apart_from_its_affix_is_one_error(self):
        doc = parse(
            ["Gumawa", "ako", "ng", "pang", "templacte"], ["VERB", "PRON", "ADP", "ADV", "NOUN"],
            [0, 0, 4, 4, 0], ["ROOT", "nsubj", "case", "amod", "obj"],
        )
        detections, errors = detect_errors(doc, LEXICON)
        spaced = [e for e in errors if "spacing" in e["reasons"]]
        self.assertEqual(
            [(e["text"], e["reasons"]) for e in spaced], [("pang templacte", ["spacing", "spelling"])]
        )
        self.assertNotIn("templacte", [e["text"] for e in errors])
        self.assertEqual(detections[3]["check"]["expected"], "pang-template")

        reparse = lambda texts: [doc] + [  # noqa: E731
            parse(t.split(), ["VERB", "PRON", "ADP", "NOUN"], [0, 0, 3, 0], ["ROOT", "nsubj", "case", "obj"])
            for t in texts[1:]
        ]
        suggestions = correct_errors(doc, detections, spaced, LEXICON, reparse)
        self.assertEqual([s["word"] for s in suggestions[3]], ["pang-template"])
        self.assertEqual(suggestions[3][0]["edit_distance"], 2)

    def test_misspelled_word_far_from_any_corpus_entry_stays_on_its_own(self):
        doc = parse(["Mag", "sxyz"], ["VERB", "NOUN"], [0, 0], ["ROOT", "obj"])
        _, errors = detect_errors(doc, LEXICON)
        self.assertNotIn("spacing", [reason for e in errors for reason in e["reasons"]])

    def test_words_written_together_are_not_checked_as_a_pair(self):
        doc = parse(["Mag", "save"], ["VERB", "VERB"], [0, 0], ["ROOT", "xcomp"], spaces=[False, False])
        _, errors = detect_errors(doc, LEXICON)
        self.assertNotIn("spacing", [reason for e in errors for reason in e["reasons"]])


class NiPrefixTest(unittest.TestCase):
    def test_ni_before_an_english_root(self):
        self.assertTrue(check("ni-check").valid)
        self.assertTrue(check("ni-submit").valid)
        result = check("nisubmit")
        self.assertEqual((result.error_type, result.expected), ("hyphenation", "ni-submit"))

    def test_ni_is_not_a_prefix_of_tagalog_roots(self):
        lexicon = FakeLexicon()
        lexicon.automata["tagalog"] = WordAutomaton.from_words(TAGALOG | {"kain"})
        self.assertFalse(check_code_switching("nikain", lexicon).valid)
        self.assertFalse(check_code_switching("ni-kain", lexicon).valid)

    def test_misspelled_root_after_ni_is_corrected(self):
        doc = parse(["Ni-chek", "ko"], ["VERB", "PRON"], [0, 0], ["ROOT", "obj"])
        detections, errors = detect_errors(doc, LEXICON)
        suggestions = correct_errors(doc, detections, errors, LEXICON, lambda texts: [doc for _ in texts])
        self.assertEqual(suggestions[0][0]["word"], "Ni-check")


class EnglishIngTest(unittest.TestCase):
    def test_misspelled_english_ing_word_is_not_root_in_linker(self):
        lexicon = FakeLexicon()
        lexicon.automata["english"] = WordAutomaton.from_words(ENGLISH | {"swim", "swimming"})
        self.assertFalse(check_code_switching("swiming", lexicon).valid)

    def test_tagalog_root_with_in_and_linker_is_kept(self):
        lexicon = FakeLexicon()
        lexicon.automata["tagalog"] = WordAutomaton.from_words(TAGALOG | {"basa"})
        result = check_code_switching("basahing", lexicon)
        self.assertTrue(result.valid)
        self.assertEqual(result.analysis["linker"], "g")


class PhrasalEntryTest(unittest.TestCase):
    def test_phrases_and_their_run_together_forms(self):
        self.assertTrue(is_phrase("nag-back up"))
        self.assertTrue(is_phrase("nag-My Day"))
        self.assertFalse(is_phrase("nag-backup"))
        self.assertFalse(is_phrase("nag-back  up"))
        self.assertEqual(run_together_forms("nag-back up"), {"nag-backup", "nag-back-up", "nagbackup"})

    def test_read_phrases(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "taglish_phrases.txt"
            path.write_text("# header\nnag-back up\nmag-log in\n", encoding="utf-8")
            phrases = read_phrases(path)
            self.assertEqual(read_phrases(Path(folder) / "missing.txt"), {})
        self.assertEqual(phrases["nagbackup"], "nag-back up")
        self.assertEqual(phrases["mag-login"], "mag-log in")

    def test_run_together_phrasal_entry_is_an_error(self):
        for word, expected in [
            ("nag-backup", "nag-back up"),
            ("Nag-backup", "Nag-back up"),
            ("nagbackup", "nag-back up"),
            ("nag-back-up", "nag-back up"),
            ("maglogin", "mag-log in"),
        ]:
            doc = parse([word, "ako"], ["VERB", "PRON"], [0, 0], ["ROOT", "nsubj"])
            detections, errors = detect_errors(doc, LEXICON)
            self.assertEqual([(e["text"], e["reasons"]) for e in errors], [(word, ["phrasal_verb"])], word)
            self.assertEqual(detections[0]["check"]["expected"], expected, word)

    def test_phrase_written_correctly_is_not_flagged(self):
        doc = parse(["Nag-back", "up", "ako"], ["VERB", "ADP", "PRON"], [0, 0, 0], ["ROOT", "compound:prt", "nsubj"])
        _, errors = detect_errors(doc, LEXICON)
        self.assertEqual(errors, [])

    def test_correction_offers_the_two_word_entry(self):
        doc = parse(["Nag-backup", "ako"], ["VERB", "PRON"], [0, 0], ["ROOT", "nsubj"])
        detections, errors = detect_errors(doc, LEXICON)
        reparse = lambda texts: [doc] + [  # noqa: E731
            parse(t.split(), ["VERB", "ADP", "PRON"], [0, 0, 0], ["ROOT", "compound:prt", "nsubj"])
            for t in texts[1:]
        ]
        suggestions = correct_errors(doc, detections, errors, LEXICON, reparse)
        self.assertEqual([s["word"] for s in suggestions[0]], ["Nag-back up"])
        self.assertEqual(suggestions[0][0]["edit_distance"], 1)
        self.assertEqual(suggestions[0][0]["languages"], ["taglish"])

    def test_variant_map_keeps_phrasal_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "variants.csv"
            path.write_text("source_form,corpus_entry\nnagbackup,nag-back up\nnagreply,nag-reply\n", encoding="utf-8")
            self.assertEqual(load_variants(path), {"nagbackup": "nag-back up", "nagreply": "nag-reply"})


class TiedSuggestionOrderTest(unittest.TestCase):
    def test_ties_keep_the_candidate_generation_order(self):
        doc = parse(["Nag-sumbit", "ako"], ["VERB", "PRON"], [0, 0], ["ROOT", "nsubj"])
        candidates = [Candidate("Nag-submit", 2), Candidate("Nag-gambit", 2)]
        ranked = rank_candidates("Nag-sumbit ako", 0, 10, candidates, LEXICON, lambda texts: [doc for _ in texts])
        self.assertEqual(ranked[0].score, ranked[1].score)
        self.assertEqual([c.word for c in ranked], ["Nag-submit", "Nag-gambit"])


if __name__ == "__main__":
    unittest.main()
