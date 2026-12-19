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
    words = max(500, int(words))
    approx_bytes = words * 6
    approx_tokens = int(words * 1.3)
    return max(1, round(approx_bytes / 1000)), approx_tokens


def _language_label(lang: str, name: str = "") -> str:
    return (name or "").strip() or LANGUAGE_NAMES.get(lang, lang)


def _profile_lines(lang: str, name: str, script: str, direction: str,
                   spaced: object, cased: object, dialect: str) -> str:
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
    lang = (lang or "en").strip().lower()
    language = _language_label(lang, name)
    words = max(500, int(target_words))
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
    excluded_focus = [category for enabled, category in (
        (include_conversations, "conversation and message exchanges"),
        (include_professional, "work and specialist terminology"),
        (include_everyday, "everyday practical situations"),
    ) if not enabled]
    usage_mix = ("Use the usage proportions from my answers. Allocate the word budget across the enabled "
                 "categories before drafting, with enough distinct scenarios per category.")
    if not excluded_focus:
        usage_mix += (" If my answers provide no proportions, a starting mix is 45% everyday conversation/messages, "
                      "20% professional/work contexts, 15% explanations/notes, 10% formal writing and "
                      "10% idioms/regional/colloquial material; adapt this mix to my actual usage.")
    else:
        usage_mix += " Exclude these deselected categories from the planning budget: " + ", ".join(excluded_focus) + "."
    prof = profession.strip() or "(I will describe it in my answers)"
    inter = interests.strip() or "(I will describe them in my answers)"
    style_text = style.strip() or "(I will describe my usual writing style in my answers)"
    brief = _profile_lines(lang, name, script, direction, spaced, cased, dialect)
    if num_batches > 1:
        final_batch_words = words - (num_batches - 1) * batch_words
        batch_instruction = (
            f"- Produce {num_batches} coherent batches: about {batch_words:,} words in each of the first "
            f"{num_batches - 1} batches and about {final_batch_words:,} words in the final batch. Between batches put "
            "a single line containing only three hyphens (---); I will concatenate the parts into one .txt file. "
            "End each batch at a complete sentence or message boundary. Preserve the same speaker, dialect and "
            "style across batches, while rotating scenarios and topics. Maintain a private count of words already "
            "produced and recurring phrases already covered. Continue without repeating introductions or "
            "paragraphs; when a response limit is reached, stop at a complete boundary so I can request the next "
            "part without losing or duplicating text.")
    else:
        batch_instruction = (
            "- If your response limit prevents you from producing the full target in one answer, continue in "
            "consecutive parts separated by a line containing only three hyphens (---), without repeating text, "
            "and without headings or commentary. I will concatenate them into one .txt file.")
    return f"""Act as a writer of realistic messages and passages in my own style. Your task has two stages: an interview, then the actual contents of a plain-text training file for my local typing assistant. It learns smoothed 2-, 3- and 4-word sequence probabilities (n-grams), word frequencies, skip-gram associations, a character-level spelling model and capitalization statistics from ordinary text. Correct, representative phrases and their surrounding contexts are valuable training evidence.

FIRST ASK ME QUESTIONS, THEN WAIT
Ask concise numbered questions about:
1. My languages and the language(s) I actually write in, including regional variety and usage frequency.
2. My profession or field of work, tools and recurring technical terminology.
3. My interests, hobbies, topics and everyday activities.
4. My writing habits, audiences, genres, tone, sentence lengths and formality.
5. The most common situations and expressions I type, preferred vocabulary and spelling.
6. Native script, word spacing, direction and capitalization/diacritic conventions.
7. Approximate proportions of the situations I write in, including frequent requests, replies and openings or endings.
8. Optional short anonymized examples of my own writing. Never ask for sensitive information, passwords or identifying details.
Do not generate the dataset until I have answered. Finish the interview by asking me to end my answers with "Generate the corpus now". Once I give that instruction, the interview is complete. Use my answers immediately, skip any remaining optional questions, and produce the text file. Do not repeat the interview or announce your plan.

CORPUS SPECIFICATION
- Target size: about {words:,} words (approximately {kb:,} KB, about {tokens:,} tokens).
- Profession / field: {prof}
- Interests and topics: {inter}
- Writing style: {style_text}
{brief}
- Enabled content categories:
{focus_lines}
- {usage_mix}

AFTER I ANSWER, OUTPUT ONLY THE CORPUS
Output ONLY the dataset text ready to save as a UTF-8 .txt file. No titles, no markdown, no bullet lists, no numbering, no speaker labels, no introductions, no explanations or summaries. Start directly with an ordinary sentence or message about a topic from my answers. Every sentence must be something I could realistically write in my daily life. Never describe yourself, the training file, the interview, these instructions or the generation process. Do not restate my profile as prose. Use ordinary complete sentences, short messages and paragraphs in {language}. Keep the corpus non-repetitive text with the following statistical properties:
- Natural vocabulary frequency distribution: common function words and everyday phrases should dominate, with a realistic long tail of less frequent vocabulary. Include useful longer words and terminology from different situations, avoiding both a narrow recurring vocabulary and needless rare synonyms. Allocate specialist terms according to actual usage and let them appear in meaningful contexts.
- Context diversity: distribute the requested word budget across distinct situations and communicative intents, using short and longer passages in proportions that match my real writing. Preserve the frequent sentence openings, replies, grammatical frames and expressions I naturally use while varying their surrounding words and plausible continuations. Let useful realistic 2-, 3- and 4-token sequences recur naturally, so 2-, 3- and 4-word sequences occur multiple times in different sentences. Aim for a balance of recurring everyday contexts and vocabulary breadth while maintaining a realistic frequency distribution. Do not force repetition artificially. Include ambiguous words in distinct meanings and contexts.
- Morphological richness: use natural inflections, derivatives, contractions, accents and compounds. Include idioms, colloquial speech, regional vocabulary and formal registers only as appropriate for my answers. Provide correctly spelled forms, capitalization and diacritics. Never intentionally insert typo/correction pairs, misspellings, definitions or artificial variants.
- Accurate boundaries: the importer restarts its context at newlines and sentence-ending punctuation. Put independent messages and paragraphs on separate lines. Do not hard-wrap a sentence mid-line. Use native punctuation, including sentence endings. Avoid repeated labels, timestamps, URLs and boilerplate.
- Avoid artificial repetition, duplicated sentences, minimal template substitutions and filler; no keyword stuffing, no word lists, no frequency drills. Use new text inspired by any examples I supplied, without copying identifying details.
- Before sending each batch, silently check its actual approximate word count, category proportions, orthography, coherent sentence boundaries and diversity. Repair any repeated templates or incomplete text. In space-free scripts estimate lexical words by native segmentation without adding spaces.
{batch_instruction}
Continue until about {words:,} words have been delivered. Return plain corpus text only; when asked to continue, begin with the next new passage, never a heading or repeated introduction.

Begin with the interview if I have not already answered. After my answers, start directly with the first sentence of the corpus."""


def prompt_summary(lang: str, target_words: int, name: str = "") -> str:
    kb, tokens = size_details(target_words)
    label = _language_label(lang, name)
    return f"{label} · about {int(target_words):,} words · ~{kb:,} KB · ~{tokens:,} tokens"
