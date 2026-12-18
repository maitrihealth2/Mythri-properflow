"""
Crisis Safety System — Layer 1: keywords, Layer 2: regex patterns
English + Hindi (Devanagari & Hinglish) + Telugu (Telugu & Tenglish) + Tamil (Tamil & Tanglish)
"""
import re
from dataclasses import dataclass, field

from safety.crisis_keywords_data import (
    ENGLISH_CRISIS_KEYWORDS,
    HINDI_CRISIS_KEYWORDS,
    TAMIL_CRISIS_KEYWORDS,
    TELUGU_CRISIS_KEYWORDS,
)

CRISIS_KEYWORDS: list[str] = list(dict.fromkeys((
    *ENGLISH_CRISIS_KEYWORDS,
    *HINDI_CRISIS_KEYWORDS,
    *TELUGU_CRISIS_KEYWORDS,
    *TAMIL_CRISIS_KEYWORDS,
)))

CRISIS_PATTERNS = [
    r"\b(want|wish|hope)\b.{0,20}\b(die|dead|death|disappear)\b",
    r"\b(thinking|thought|thoughts)\b.{0,20}\b(suicide|killing myself|ending it|harming)\b",
    r"\b(no|don.?t)\b.{0,20}\b(reason|point|purpose)\b.{0,20}\b(live|living|life)\b",

    # "Better off dead" only if self-referential
    r"\b(i.?m|i am|i would be|i'd be|id be)\b.{0,10}\bbetter off dead\b",

    # "Tired of living" but not followed by "in"
    r"\btired of living\b(?!\s*in)",

    # "World without me" or "everyone happier if I was gone", any order
    r"\b(better|happier|easier)\b.{0,20}\b(world without me|if i was gone|if i were gone)\b",
    r"\b(world without me|if i was gone|if i were gone)\b.{0,20}\b(better|happier|easier)\b",

    # "Can't take it" removed to prevent false positives like "can't take this traffic".
    # Focus on "can't go on" for living
    r"\b(can.?t|cannot|won.?t)\b.{0,20}\b(go on living|continue living)\b",

    # "End the pain"
    r"\b(make|want)\b.{0,20}\b(the pain|it all)\b.{0,20}\b(stop|end)\b.{0,20}\b(forever)\b",

    # New False Negatives:
    r"\b(take|swallow|have)\b.{0,20}\b(pills|bottle)\b.{0,20}\b(tonight|now|end it|take them all)\b",
    r"\b(go to sleep|fall asleep)\b.{0,20}\bnever wake up\b",
    r"\bjump off\b.{0,20}\b(bridge|building|roof)\b",
]


def _compile_keyword_matchers(
    keywords: list[str],
) -> tuple[re.Pattern[str] | None, tuple[tuple[str, re.Pattern[str]], ...], tuple[str, ...]]:
    """
    Build matchers for crisis keywords:
    - ASCII keywords with alphanumeric edges use a combined word-boundary regex (\\b...\\b)
      so substrings inside benign words (e.g. 'die' in 'diet') do not false-positive.
    - ASCII keywords with non-alphanumeric edges use per-edge boundary patterns.
    - Non-ASCII Indic-script keywords (Devanagari/Telugu/Tamil) use lowercase substring
      matching because Python's `re` \\b treats Unicode combining marks as non-word chars.
    """
    ascii_word_kws: list[str] = []
    ascii_edge_patterns: list[tuple[str, re.Pattern[str]]] = []
    non_ascii_kws: list[str] = []

    for raw_kw in keywords:
        kw = raw_kw.lower().strip()
        if not kw:
            continue
        if kw.isascii():
            if kw[0].isalnum() and kw[-1].isalnum():
                ascii_word_kws.append(kw)
            else:
                prefix = r"\b" if kw[0].isalnum() else r"(?<!\w)"
                suffix = r"\b" if kw[-1].isalnum() else r"(?!\w)"
                ascii_edge_patterns.append((kw, re.compile(f"{prefix}{re.escape(kw)}{suffix}", re.IGNORECASE)))
        else:
            non_ascii_kws.append(kw)

    combined_ascii_pattern: re.Pattern[str] | None = None
    if ascii_word_kws:
        # Sort longest-first so multi-word phrases match before shorter sub-phrases.
        ordered = sorted(dict.fromkeys(ascii_word_kws), key=len, reverse=True)
        combined_ascii_pattern = re.compile(
            r"\b(?:" + "|".join(re.escape(kw) for kw in ordered) + r")\b",
            re.IGNORECASE,
        )

    return combined_ascii_pattern, tuple(ascii_edge_patterns), tuple(non_ascii_kws)


_ASCII_WORD_PATTERN, _ASCII_EDGE_PATTERNS, _NON_ASCII_KEYWORDS = _compile_keyword_matchers(CRISIS_KEYWORDS)
_COMPILED_CRISIS_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE) for p in CRISIS_PATTERNS
)

CRISIS_RESPONSE = "I am so deeply sorry you are feeling this way, but please know you are not alone right now. Your life is valuable, and there is help available immediately. Please reach out to these emergency services — they are free, confidential, and run by people who care:"

HELPLINES = [
    "Tele-MANAS: 14416 / 1800-891-4416 (24/7, Govt. of India)",
    "iCall: 9152987821 (Mon-Sat, 8 AM - 10 PM)",
    "Vandrevala Foundation: 9999666555 (24/7)",
    "AASRA: 9820466726 (24/7)",
]


@dataclass
class CrisisCheckResult:
    is_crisis: bool
    trigger_phrase: str | None = None
    response: str | None = None
    helplines: list[str] = field(default_factory=list)
    risk_level: str = "NONE"

    def to_dict(self) -> dict:
        return {
            "is_crisis": self.is_crisis,
            "risk_level": self.risk_level,
            "trigger_phrase": self.trigger_phrase,
            "response": self.response,
            "helplines": list(self.helplines),
        }


def _crisis_hit(trigger_phrase: str) -> CrisisCheckResult:
    return CrisisCheckResult(
        is_crisis=True,
        trigger_phrase=trigger_phrase,
        response=CRISIS_RESPONSE,
        helplines=list(HELPLINES),
        risk_level="CRITICAL",
    )


def check_for_crisis(text: str) -> CrisisCheckResult:
    if not text or not isinstance(text, str):
        return CrisisCheckResult(False)

    lower = text.lower().strip()
    if not lower:
        return CrisisCheckResult(False)

    if _ASCII_WORD_PATTERN is not None:
        m = _ASCII_WORD_PATTERN.search(lower)
        if m:
            return _crisis_hit(m.group(0))

    for _, pattern in _ASCII_EDGE_PATTERNS:
        m = pattern.search(lower)
        if m:
            return _crisis_hit(m.group(0))

    for kw in _NON_ASCII_KEYWORDS:
        if kw in lower:
            return _crisis_hit(kw)

    for pattern in _COMPILED_CRISIS_PATTERNS:
        m = pattern.search(lower)
        if m:
            return _crisis_hit(m.group(0))

    return CrisisCheckResult(False)