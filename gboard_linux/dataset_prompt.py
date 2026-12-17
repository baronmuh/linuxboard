"""Prompt builder for personalized pretraining datasets (any language).

The prompt mirrors how the engine actually learns and adapts to the selected
language profile:

* word frequencies and pooled 2–4-token context statistics (n-grams);
* a character/grapheme n-gram spelling model;
* learned casing/diacritic statistics (when the script has case);
* skip-gram associations and correction preferences;
* grapheme-cluster tokens for writing systems that do not separate words by
  spaces (Han/Kana/Thai/Lao/Khmer/Myanmar/etc.).

The generated interview and writing brief changes with the language's script,
direction, spacing and casing properties instead of merely replacing a
language name in an English-oriented template.  For large budgets it asks for
several coherent, non-repeating batches that can be concatenated into one
UTF-8 ``.txt`` file.
"""
from __future__ import annotations

# Compatibility labels used by old code/tests; arbitrary languages use their
# configured display name or the language tag itself.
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
    """Return estimated (kilobytes, token-equivalents) for a word budget."""
    words = max(500, int(words))
    approx_bytes = words * 6
    approx_tokens = int(words * 1.3)
    return max(1, round(approx_bytes / 1000)), approx_tokens


def _language_label(lang: str, name: str = "") -> str:
    return (name or "").strip() or LANGUAGE_NAMES.get(lang, lang)


def _profile_lines(lang: str, name: str, script: str, direction: str,
                   spaced: object, cased: object, dialect: str) -> str:
    """Language-adaptive writing-system brief (no hardcoded language list)."""
    label = _language_label(lang, name)
    lines: list[str] = []
    lines.append(f"- Target language: {label} ({lang}). Write ALL generated training material in {label}, "
                 "with the vocabulary, grammar, spelling, script and punctuation that native speakers actually use.")
    if script.strip():
        lines.append(f"- Writing system: {script.strip()}. Use its native characters and orthographic conventions "
                     "throughout; do not transliterate into Latin letters unless my answers explicitly say that "
                     "transliteration or romanization is part of my everyday writing.")
    else:
        lines.append("- Writing system: use the language's native script (confirm which script/variant is standard "
                     "for my region during the interview; do not default to Latin letters).")
    if str(direction).lower() == "rtl":
        lines.append("- Text direction: right-to-left. Follow native right-to-left punctuation, digit ordering and "
                     "bidirectional handling when Latin-script names or technical terms appear inside the text.")
    elif str(direction).lower() == "ltr":
        lines.append("- Text direction: left-to-right. Follow the language's native punctuation and spacing.")
    else:
        lines.append("- Text direction and punctuation: confirm and follow the language's native conventions; "
                     "never assume English punctuation or text direction.")
    if str(spaced).lower() in ("0", "false", "no") or spaced is False:
        lines.append("- Word spacing: this writing system does not put spaces between words. Do not insert "
                     "artificial spaces between words; use natural sentence/phrase punctuation. Include a rich "
                     "variety of common multicharacter words, particles, suffixes and morphological patterns in "
                     "natural sentences because the engine learns grapheme-cluster sequences for this script.")
    elif str(spaced).lower() in ("1", "true", "yes") or spaced is True:
        lines.append("- Word spacing: use normal spaces and punctuation between words as native writers do.")
    else:
        lines.append("- Word spacing: confirm during the interview whether the language uses spaces between words "
                     "and follow its native convention (do not assume spaces or their absence).")
    if str(cased).lower() in ("0", "false", "no") or cased is False:
        lines.append("- Letter casing: this writing system has no upper/lower case. Do not add Latin-style letter "
                     "capitalization; focus on natural particles, word order, honorifics and morphology.")
    elif str(cased).lower() in ("1", "true", "yes") or cased is True:
        lines.append("- Letter casing: follow the language's real capitalization conventions (sentence starts, "
                     "proper names, titles, and any language-specific case rules); include both lowercase and "
                     "capitalized forms wherever native writing naturally uses them.")
    else:
        lines.append("- Letter casing: follow the language's native capitalization convention, including any "
                     "language-specific rules for proper names, titles or sentence starts; if the script has no "
                     "case, do not invent it.")
    if dialect.strip():
        lines.append(f"- Dialect / regional variety: {dialect.strip()}. Use its authentic regional vocabulary, "
                     "spelling and expressions while staying intelligible to speakers of the standard variety.")
    else:
        lines.append("- Dialect / regional variety: ask which country/region and register I write in and use that "
                     "variety consistently, including regional vocabulary, spelling and idiomatic usage.")
    lines.append("- Language-specific subtleties for prediction and autocorrection: reflect the language's real "
                 "morphology and inflections (prefixes, suffixes, particles, clitics, case endings, verb forms), "
                 "diacritics/combining marks, natural punctuation, honorific/register choices, common function "
                 "words, contractions/elisions, compound-word behaviour, numerals and dates, and code-switching "
                 "with English or other languages only where a real speaker would do so. Do not force English-like "
                 "word order, spacing or capitalization onto the language.")
    return "\n".join(lines)


def build_prompt(lang: str = "en", target_words: int = 15000,
                 profession: str = "", interests: str = "",
                 style: str = "", include_conversations: bool = True,
                 include_professional: bool = True,
                 include_everyday: bool = True, name: str = "",
                 script: str = "", direction: str = "auto",
                 spaced: object = "auto", cased: object = "auto",
                 dialect: str = "", batch_words: int = 2500) -> str:
    """Build a ready-to-copy, language-adaptive prompt for training text."""
    lang = (lang or "en").strip().lower()
    language = _language_label(lang, name)
    words = int(target_words)
    kb, tokens = size_details(words)
    batch_words = max(500, int(batch_words or 2500))
    num_batches = max(1, (words + batch_words - 1) // batch_words)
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
    brief = _profile_lines(lang, name, script, direction, spaced, cased, dialect)
    if num_batches > 1:
        batch_instruction = (
            f"- Produce the dataset in {num_batches} coherent batches of about {batch_words:,} words each "
            f"(about {batch_words * 6 // 1000:,} KB per batch). Between batches put a single line containing only "
            "three hyphens (---); I will concatenate the parts into one .txt file. Each batch must cover a "
            "different mix of situations/themes while keeping the same speaker, dialect, terminology and style "
            "consistent. Continue naturally from the previous batch without re-introducing yourself, repeating "
            "paragraphs or reusing sentences. Do not stop with an offer to continue; keep writing batch by batch "
            "until all batches reach the target size.")
    else:
        batch_instruction = (
            "- If your response limit prevents you from producing the full target in one answer, continue in "
            "consecutive parts separated by a line containing only three hyphens (---), without repeating text, "
            "and without headings or commentary. I will concatenate them into one .txt file.")
    return f"""You are helping me create a high-quality, personalized text dataset that I will import into a local, offline typing assistant. The assistant learns from ordinary running text: it estimates word frequencies, smoothed 2-, 3- and 4-word sequence probabilities (n-grams), a character-level spelling model, capitalization statistics, skip-gram associations and spelling-correction preferences from the files I import. It then uses those statistics for next-word prediction, autocompletion, autocorrection and spelling/accent restoration. Because it learns contextual sequences, the most useful dataset is natural, coherent, varied text in which words and realistic phrases appear many times in meaningful contexts.

IMPORTANT — FIRST ASK ME QUESTIONS, THEN WAIT:
Before writing any dataset text, ask me a concise set of numbered questions to understand me. Ask about:
1. My languages and the language(s) I actually write in, including how often I use each one, my dialect and country/region.
2. My profession or field of work, the tools I use, and the specialist terminology I type regularly.
3. My interests, hobbies, topics I read about and activities in my everyday life.
4. My writing habits: typical audiences, formality, sentence length, tone, punctuation habits, and whether I write emails, chats, notes, reports, documentation or creative text.
5. The most common situations and expressions I type, plus any specific vocabulary, names or spelling conventions I want represented.
6. The script, text direction, word spacing, capitalization/diacritic conventions and regional spelling I expect for {language}, if there is more than one common variety.
Ask no more than 8 questions at a time, ask them in clear language I understand, wait for my answers, and ask brief follow-ups only if something important is missing. Confirm the language variety and writing conventions before writing. Do not generate the dataset until I have answered.

TARGET DATASET SETTINGS:
- Target size: about {words:,} words (approximately {kb:,} KB, about {tokens:,} tokens). Produce roughly this amount of text; a single continuous .txt file of this size is ideal (batch-separated with --- only when needed).
- Personalization:
  - Profession / field: {prof}
  - Interests and topics: {inter}
  - Writing style and habits: {style_text}
- Language and writing-system brief:
{brief}
- Emphasise these kinds of material:
{focus_lines}

CORPUS QUALITY — what produces the greatest measurable improvement:
- Natural vocabulary frequency distribution: common words and function words must dominate as in real language, with a realistic long tail of less common words. Do not fill the text with rare words, buzzwords or an artificially even vocabulary.
- Realistic grammar and syntax: varied sentence lengths and structures, natural word order, questions, responses, statements, exclamations, instructions, comparisons and clarifications; include common grammatical tendencies and collocations repeatedly in different sentences.
- Morphological richness: natural inflections and derived forms (plurals, gender, tense/aspect, person, case, clitics, particles, comparatives, compounds) used where the language actually uses them; do not list paradigms mechanically outside sentences.
- Expressions and register: mix common expressions, idioms, colloquial speech, regional vocabulary, formal writing, informal chat, polite/honorific forms, technical/professional language and everyday conversation in proportions that match my answers. Include uncommon expressions occasionally, never as a dominant mass.
- Contextual relationships: repeat important phrases and collocations across different contexts and neighbouring words so the engine sees realistic 2-, 3- and 4-token sequences multiple times; vary the surrounding sentence so it learns associations rather than one memorised sentence.
- Natural orthography: correct native punctuation, spacing, diacritics/combining marks, capitalization (or its absence), numerals, dates and quotation conventions. Keep diacritics and combining marks accurate; never drop or invent them.
- Realistic writing scenarios: conversations, chat threads, short replies, emails, notes, reports, documentation, explanations, plans, instructions, narratives and workplace exchanges as appropriate for my answers.
- Avoid artificial repetition, duplicated paragraphs or template sentences with one word swapped. Avoid biased or artificial vocabulary distributions (no keyword stuffing, no word lists, no dictionary entries, no frequency drills, no excessive rare words). Aim for roughly 45% everyday conversation/messages, 20% professional/work contexts, 15% explanations/notes, 10% formal writing and 10% idioms/regional/colloquial material, adjusted to what I tell you about my actual usage.

AFTER I ANSWER, GENERATE TRAINING TEXT WITH THESE PROPERTIES:
- Output ONLY the dataset text, ready to save as a UTF-8 .txt file. No titles, no markdown, no bullet lists, no headers, no numbered sections, no commentary about what you are doing, no explanations and no code fences.
- Write rich, realistic, diverse {language} prose in the native script and variety confirmed during the interview: natural paragraphs, dialogues, conversations, email and message exchanges, notes, explanations, instructions and workplace exchanges, as appropriate for my answers.
- Use realistic sentence lengths and varied vocabulary. Let common words, collocations, multi-word expressions and professional terms repeat naturally in different contexts so that 2-, 3- and 4-word sequences occur multiple times. Do not force repetition artificially and do not pad the text.
- Include the specific terminology, names, places, tools and expressions from my answers, embedded in ordinary sentences rather than isolated lists. Include short contextual associations and realistic phrases a person would actually type.
- Match my stated writing style, tone and formality while still showing some natural variety. If I write in several situations, include separate passages for each (for example messages to colleagues, personal notes, customer emails, technical descriptions, casual chats, daily plans or hobby-related writing).
- Prefer complete, sensible, non-repetitive text over random word lists, keyword dumps, dictionary entries, repeated template sentences or artificial word-frequency drills. Every sentence should feel like something a real person could write or read.
- Avoid factual claims that could be dangerous or misleading, and avoid invented private data about real people. Plausible everyday scenarios and general knowledge are fine.
- Do not duplicate paragraphs or recycle the same sentence with small edits. Keep the material varied across the whole file.
{batch_instruction}
- If the requested length is long, continue naturally in the same file without a summary or sign-off until you reach approximately {words:,} words. Do not stop early with an offer to continue; produce the full requested amount in one response if possible, or in consecutive parts that I can concatenate directly with no headings.

Begin by asking your questions and waiting for my answers."""


def prompt_summary(lang: str, target_words: int, name: str = "") -> str:
    kb, tokens = size_details(target_words)
    label = _language_label(lang, name)
    return f"{label} · about {int(target_words):,} words · ~{kb:,} KB · ~{tokens:,} tokens"
