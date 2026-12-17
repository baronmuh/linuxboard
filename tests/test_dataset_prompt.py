import unittest

from gboard_linux.dataset_prompt import (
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


if __name__ == "__main__":
    unittest.main()
