import unittest

from linuxboard.dataset_prompt import (
    LANGUAGE_NAMES,
    SIZE_PRESETS,
    build_prompt,
    prompt_summary,
    size_details,
)


class DatasetPromptTests(unittest.TestCase):
    def test_default_prompt_reflects_language_and_size(self):
        p = build_prompt("en", 15000)
        self.assertIn("Target language: English (en)", p)
        self.assertIn("about 15,000 words", p)
        self.assertIn("90 KB", p)
        self.assertIn("19,500 tokens", p)

    def test_prompt_instructs_interview_first_then_varied_contextual_text(self):
        p = build_prompt("en", 15000)
        for phrase in (
            "FIRST ASK ME QUESTIONS, THEN WAIT",
            "My languages and the language(s) I actually write in",
            "My profession or field of work",
            "My interests, hobbies, topics",
            "My writing habits",
            "The most common situations and expressions",
            "Do not generate the dataset until I have answered",
            "smoothed 2-, 3- and 4-word sequence probabilities (n-grams)",
            "character-level spelling model",
            "capitalization statistics",
            "Output ONLY the dataset text",
            "UTF-8 .txt",
            "No titles, no markdown, no bullet lists",
            "non-repetitive text",
            "Do not force repetition artificially",
            "2-, 3- and 4-word sequences occur multiple times",
        ):
            self.assertIn(phrase, p)

    def test_options_change_generated_prompt(self):
        p = build_prompt(
            "fr", 40000,
            profession="ingénierie aéronautique",
            interests="randonnée et photographie",
            style="e-mails courts et formels",
            include_conversations=False,
            include_professional=True,
            include_everyday=False,
        )
        self.assertIn("French (fr)", p)
        self.assertIn("40,000 words", p)
        self.assertIn("240 KB", p)
        self.assertIn("ingénierie aéronautique", p)
        self.assertIn("randonnée et photographie", p)
        self.assertIn("e-mails courts et formels", p)
        self.assertIn("professional and technical terminology", p)
        self.assertNotIn("natural conversations, chat messages", p)
        self.assertNotIn("everyday expressions, practical situations", p)

    def test_size_presets_and_summary_are_derived(self):
        self.assertEqual([w for _, w in SIZE_PRESETS], sorted(w for _, w in SIZE_PRESETS))
        self.assertEqual(size_details(5000), (30, 6500))
        self.assertEqual(prompt_summary("fr", 40000), "French · about 40,000 words · ~240 KB · ~52,000 tokens")
        self.assertEqual(LANGUAGE_NAMES["fr"], "French")

    def test_prompt_adapts_to_arabic_rtl_dialect_and_script(self):
        p = build_prompt("ar", 15000, name="Arabic", script="Arabic", direction="rtl",
                         spaced=True, cased=True, dialect="Egyptian Arabic")
        self.assertIn("Arabic (ar)", p)
        self.assertIn("right-to-left", p)
        self.assertIn("Egyptian Arabic", p)
        self.assertIn("Writing system: Arabic", p)
        self.assertIn("follow the language's real capitalization conventions", p)
        self.assertIn("morphology and inflections", p)

    def test_prompt_adapts_to_chinese_continuous_no_case(self):
        p = build_prompt("zh", 15000, name="中文", script="Han", direction="ltr",
                         spaced=False, cased=False, dialect="Simplified Chinese")
        self.assertIn("中文 (zh)", p)
        self.assertIn("does not put spaces between words", p)
        self.assertIn("grapheme-cluster sequences", p)
        self.assertIn("no upper/lower case", p)
        self.assertNotIn("use normal spaces and punctuation between words", p)

    def test_prompt_supports_large_batched_generation_and_quality_guidance(self):
        p = build_prompt("sw", 40000, name="Kiswahili", batch_words=2500)
        self.assertIn("40000", p.replace(",", ""))
        self.assertIn("16 coherent batches", p)
        self.assertIn("three hyphens (---)", p)
        for phrase in ("Natural vocabulary frequency distribution", "realistic long tail",
                       "Morphological richness", "idioms, colloquial speech, regional vocabulary",
                       "realistic 2-, 3- and 4-token sequences", "Avoid artificial repetition",
                       "no keyword stuffing, no word lists", "45% everyday conversation"):
            self.assertIn(phrase, p)

    def test_prompt_respects_deselected_categories_and_exact_remaining_batch_size(self):
        generated_prompt = build_prompt("en", 5700, include_conversations=False,
                                        include_professional=False, batch_words=2500)
        self.assertIn("3 coherent batches", generated_prompt)
        self.assertIn("about 700 words in the final batch", generated_prompt)
        self.assertIn("Exclude these deselected categories from the planning budget: conversation and message exchanges, work and specialist terminology", generated_prompt)
        self.assertNotIn("45% everyday conversation", generated_prompt)

    def test_prompt_teaches_import_boundaries_and_clean_orthographic_evidence(self):
        generated_prompt = build_prompt("fr", 500)
        for phrase in ("restarts its context at newlines and sentence-ending punctuation",
                       "Do not hard-wrap a sentence", "Never intentionally insert typo/correction pairs",
                       "silently check its actual approximate word count", "anonymized examples"):
            self.assertIn(phrase, generated_prompt)

    def test_unknown_language_code_gets_generic_adaptive_prompt(self):
        p = build_prompt("qaa", 5000, name="Testish")
        self.assertIn("Testish (qaa)", p)
        self.assertIn("native script", p)
        self.assertIn("do not assume spaces", p.lower())


if __name__ == "__main__":
    unittest.main()
