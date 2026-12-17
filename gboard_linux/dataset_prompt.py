"""Prompt builder for personalized pretraining datasets.

The prompt is intentionally explicit about how the typing engine learns:
smoothed 2–4-gram word sequence statistics, a character spelling model, word
casing statistics and word frequencies, all learned from ordinary running text.
It therefore asks an AI assistant for natural, varied, contextual prose rather
than word lists or repetitive filler.
"""
from __future__ import annotations

LANGUAGE_NAMES = {
    "en": "English",
    "fr": "French",
}

SIZE_PRESETS = (
    ("Short — about 5,000 words", 5000),
    ("Medium — about 15,000 words", 15000),
    ("Large — about 40,000 words", 40000),
    ("Very large — about 80,000 words", 80000),
)


def size_details(words: int) -> tuple[int, int]:
    """Return estimated (kilobytes, tokens) for a word budget."""
    words = max(500, int(words))
    approx_bytes = words * 6
    approx_tokens = int(words * 1.3)
    return max(1, round(approx_bytes / 1000)), approx_tokens


def build_prompt(lang: str = "en", target_words: int = 15000,
                 profession: str = "", interests: str = "",
                 style: str = "", include_conversations: bool = True,
                 include_professional: bool = True,
                 include_everyday: bool = True) -> str:
    """Build a ready-to-copy prompt for generating personalized training text."""
    lang = (lang or "en").lower()
    language = LANGUAGE_NAMES.get(lang, lang)
    words = int(target_words)
    kb, tokens = size_details(words)
    focus: list[str] = []
    if include_conversations:
        focus.append("natural conversations, chat messages, email exchanges and short replies")
    if include_professional:
        focus.append("professional and technical terminology used in real sentences")
    if include_everyday:
        focus.append("everyday expressions, practical situations and common collocations")
    focus_lines = "\n".join(f"- {item}" for item in focus) or "- natural prose in varied realistic situations"
    prof = profession.strip() or "(I will describe it in my answers)"
    inter = interests.strip() or "(I will describe them in my answers)"
    style_text = style.strip() or "(I will describe my usual writing style in my answers)"

    return f"""You are helping me create a high-quality, personalized text dataset that I will import into a local, offline typing assistant. The assistant learns from ordinary running text: it estimates word frequencies, smoothed 2-, 3- and 4-word sequence probabilities (n-grams), a character-level spelling model, and capitalization statistics from the files I import. It then uses those statistics for next-word prediction, autocompletion, autocorrection and spelling-accent restoration. Because it learns contextual sequences, the most useful dataset is natural, coherent, varied text in which words and realistic phrases appear many times in meaningful contexts.

IMPORTANT — FIRST ASK ME QUESTIONS, THEN WAIT:
Before writing any dataset text, ask me a concise set of numbered questions to understand me. Ask about:
1. My languages and the language(s) I actually write in, including how often I use each one.
2. My profession or field of work, the tools I use, and the specialist terminology I type regularly.
3. My interests, hobbies, topics I read about and activities in my everyday life.
4. My writing habits: typical audiences, formality, sentence length, tone, punctuation habits, and whether I write emails, chats, notes, reports, documentation or creative text.
5. The most common situations and expressions I type, plus any specific vocabulary, names or spelling conventions I want represented.
Ask no more than 8 questions at a time, wait for my answers, and ask brief follow-ups only if something important is missing. Do not generate the dataset until I have answered.

TARGET DATASET SETTINGS:
- Target language: {language} ({lang}). Write the generated training material in {language}, with authentic spelling, accents, punctuation and natural grammar for that language. (Questions to me may be in English.)
- Target size: about {words:,} words (approximately {kb:,} KB, about {tokens:,} tokens). Produce roughly this amount of text; a single continuous .txt file of this size is ideal.
- Personalization:
  - Profession / field: {prof}
  - Interests and topics: {inter}
  - Writing style and habits: {style_text}
- Emphasise these kinds of material:
{focus_lines}

AFTER I ANSWER, GENERATE TRAINING TEXT WITH THESE PROPERTIES:
- Output ONLY the dataset text, ready to save as a UTF-8 .txt file. No titles, no markdown, no bullet lists, no headers, no numbered sections, no commentary about what you are doing, no explanations and no code fences.
- Write rich, realistic, diverse {language} prose: natural paragraphs, dialogues, conversations, email and message exchanges, notes, explanations, instructions and workplace exchanges, as appropriate for my answers.
- Use realistic sentence lengths and varied vocabulary. Let common words, collocations, multi-word expressions and professional terms repeat naturally in different contexts so that 2-, 3- and 4-word sequences occur multiple times. Do not force repetition artificially and do not pad the text.
- Include the specific terminology, names, places, tools and expressions from my answers, embedded in ordinary sentences rather than isolated lists. Include short contextual associations and realistic phrases a person would actually type.
- Match my stated writing style, tone and formality while still showing some natural variety. If I write in several situations, include separate passages for each (for example messages to colleagues, personal notes, customer emails, technical descriptions, casual chats, daily plans or hobby-related writing).
- Prefer complete, sensible, non-repetitive text over random word lists, keyword dumps, dictionary entries, repeated template sentences or artificial word-frequency drills. Every sentence should feel like something a real person could write or read.
- Avoid factual claims that could be dangerous or misleading, and avoid invented private data about real people. Plausible everyday scenarios and general knowledge are fine.
- Do not duplicate paragraphs or recycle the same sentence with small edits. Keep the material varied across the whole file.
- If the requested length is long, continue naturally in the same file without a summary or sign-off until you reach approximately {words:,} words. Do not stop early with an offer to continue; produce the full requested amount in one response if possible, or in consecutive parts that I can concatenate directly with no headings.

Begin by asking your questions and waiting for my answers."""


def prompt_summary(lang: str, target_words: int) -> str:
    kb, tokens = size_details(target_words)
    name = LANGUAGE_NAMES.get(lang, lang)
    return f"{name} · about {int(target_words):,} words · ~{kb:,} KB · ~{tokens:,} tokens"
