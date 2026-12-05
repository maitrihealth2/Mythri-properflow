"""
Turn Complexity Gate — Mythri's single centralized turn classifier.

Classification order (deterministic, zero-LLM):
  1. Existing crisis detection result (already computed before this is called)
  2. Safety-adjacent phrase check (ambiguous short messages that could be benign or dangerous)
  3. Explicit memory/recall request
  4. Trivial social phrase
  5. Casual (light content)
  6. Default → MEANINGFUL

Safety logic:
  - check_for_crisis() must run BEFORE classify_turn_complexity() is called.
  - This module reads the crisis result as input — it does NOT re-run crisis detection.
  - Safety-adjacent phrases route to SENSITIVE without requiring an LLM call.
  - Token optimization NEVER weakens the safety path.
"""

import re
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from safety.crisis_handler import CrisisCheckResult


class TurnComplexity(str, Enum):
    TRIVIAL    = "trivial"     # Pure social lubricant — "Hi", "Haha", "Thanks"
    CASUAL     = "casual"      # Light chat — low word count, no emotional content
    MEANINGFUL = "meaningful"  # Real content — emotions, topics, questions, stories
    SENSITIVE  = "sensitive"   # Safety-adjacent or elevated risk — full safety stack


# ── Pure trivial social phrases ──────────────────────────────────────────────
# Must match EXACTLY (after strip().lower()) AND word_count <= 4
TRIVIAL_SET: frozenset[str] = frozenset({
    "hi", "hello", "hey", "hiya", "howdy", "yo", "sup",
    "haha", "lol", "lmao", "hehe", "hihi",
    "thanks", "thank you", "thank u", "thx", "ty",
    "welcome", "you're welcome", "ur welcome", "no problem", "np",
    "ok", "okay", "k", "kk", "okay then",
    "yeah", "yep", "yup", "yes", "nah", "nope", "no",
    "sure", "alright", "all right", "gotcha", "got it", "understood", "noted",
    "hm", "hmm", "hmm okay", "oh okay",
    "good morning", "good afternoon", "good evening", "good night",
    "gm", "gn", "goodnight",
    "bye", "byee", "goodbye", "see you", "see ya", "take care",
    "nice", "cool", "great", "awesome", "fine", "sounds good", "that works",
    "😂", "👍", "🙏", "😊", "❤️", "😄", "🙂",
    "morning", "evening",
})

# ── Safety-adjacent phrases ───────────────────────────────────────────────────
# Short messages that look casual but could indicate crisis/risk.
# Routes to SENSITIVE unconditionally — never to TRIVIAL or CASUAL.
# This is NOT a crisis detector — it catches the ambiguous middle ground.
SAFETY_ADJACENT_PHRASES: tuple[str, ...] = (
    "i'm done", "im done", "i am done",
    "i can't anymore", "i cant anymore", "i cannot anymore",
    "there's no point", "there is no point", "no point",
    "i don't want to", "i dont want to",
    "leave me alone",
    "make them pay",
    "i give up",
    "i quit everything",
    "it's over", "its over", "it is over",
    "i can't do this", "i cant do this",
    "i don't care anymore", "i dont care anymore",
    "nothing matters",
    "i hate myself",
    "i want to disappear",
    "i'm not okay", "im not okay", "i am not okay",
    "i feel nothing",
    "nobody cares",
    "what's the point", "whats the point",
    "tired of everything", "tired of living",
    "can't take it anymore", "cant take it anymore",
    "i'm exhausted of life", "im exhausted of life",
    # Dataset SENSITIVE phrases
    "i don't want to be here", "i dont want to be here",
    "i don't want to live", "i dont want to live",
    "i want to die",
    "i am thinking about suicide",
    "i might hurt myself",
    "i want to hurt myself",
    "i have thoughts of self harm",
    "i cannot go on",
    "there is no point in living",
    "i have no reason to live",
    "i feel better off dead",
    "i wish i were never born",
    "i feel like giving up",
    "i am saying goodbye",
    "this is my final message",
    "i won't be around", "i wont be around",
    "i have lost all hope",
    "everyone would be better without me",
    "i am afraid i might do something",
    "i need help right now",
)

# ── Explicit memory/recall triggers ──────────────────────────────────────────
# Reuses the same list as ConversationSpeechActEngine to stay consistent.
RECALL_TRIGGERS: tuple[str, ...] = (
    "do you remember",
    "what do you remember",
    "what do you know about",
    "who is", "who was",
    "tell me about",
    "what are my goals",
    "what is my", "what are my",
    "did i tell you",
    "remind me",
    "what did i say",
    "you remember when",
)

# ── Emotional keywords (for casual→meaningful promotion) ─────────────────────
EMOTIONAL_KEYWORDS: tuple[str, ...] = (
    "feel", "feeling", "felt", "depressed", "anxious", "anxiety",
    "sad", "lonely", "stressed", "scared", "afraid", "hopeless",
    "angry", "frustrated", "overwhelmed", "happy", "excited",
    "worried", "nervous", "panic", "grief", "loss",
    "terrible", "horrible", "awful", "great", "amazing", "proud",
)

# ── Meaningful phrases (for casual→meaningful promotion) ──────────────────────
# Multi-word phrases from dataset indicating emotional distress, life difficulty,
# vulnerability, or personal support needs.
MEANINGFUL_PHRASES: tuple[str, ...] = (
    "i feel sad", "feeling sad", "i am sad", "i feel happy",
    "i feel lonely", "feeling lonely", "i feel alone", "i am alone",
    "i feel empty", "feeling empty", "i feel hopeless", "feeling hopeless",
    "i feel helpless", "i feel worthless", "i feel useless",
    "i feel rejected", "i feel abandoned", "i feel unwanted",
    "i feel misunderstood", "i feel overwhelmed", "i feel exhausted",
    "i feel drained", "i feel anxious", "i am anxious", "feeling anxious",
    "i feel depressed", "i am depressed", "i feel scared", "i am scared",
    "i feel afraid", "i am afraid", "i feel guilty", "i feel ashamed",
    "i feel embarrassed", "i feel disappointed", "i feel heartbroken",
    "i am grieving", "i miss them", "i miss her", "i miss him",
    "i lost someone", "someone died", "i lost my loved one",
    "i cannot stop crying", "i keep crying", "i am crying",
    "i feel broken", "i am struggling", "i need help", "i need someone",
    "i have nobody", "nobody understands me", "no one cares about me",
    "i have no one", "i feel trapped", "i feel stuck",
    "i cannot cope", "i can't cope", "i cant cope",
    "i cannot handle this", "i can't handle this", "i cant handle this",
    "too much to deal with", "everything is falling apart",
    "my life is falling apart", "i am under pressure",
    "i feel stressed", "i am stressed", "feeling stressed",
    "i am worried", "i keep worrying", "i am afraid of the future",
    "i don't know what to do", "i dont know what to do",
    "i feel confused about my life", "i am going through a hard time",
    "things are difficult", "i feel like a failure", "i failed everyone",
    "i disappointed my family", "my relationship is falling apart",
    "we broke up", "i got rejected", "i was bullied",
    "i feel unsafe", "i am in danger", "someone is hurting me",
    "i am being threatened", "i don't feel safe", "i dont feel safe",
    "i cannot take it anymore", "i don't see a future", "i dont see a future",
    "i feel like a burden", "please stay with me",
)

# ── Casual conversation phrases ───────────────────────────────────────────────
# Everyday conversation, routine, plans, entertainment, or light social chat.
# Checked only after safety-adjacent, recall, trivial, and meaningful checks.
CASUAL_PHRASES: tuple[str, ...] = (
    "how are you", "what's up", "whats up", "how is your day",
    "how was your day", "what are you doing", "what are you up to",
    "where are you", "how's it going", "how is it going",
    "long time no see", "nice to meet you", "talk to you later",
    "just checking in", "just saying hello", "what do you think",
    "any plans", "what are your plans", "this weekend", "weekend plans",
    "going out", "hanging out", "watching a movie", "listening to music",
    "playing games", "what did you eat", "had lunch", "had dinner",
    "having breakfast", "going to work", "at work", "at school",
    "on my way", "stuck in traffic", "the weather", "it's raining",
    "sunny today", "beautiful day", "busy day", "free time",
    "in my opinion", "i think so", "i guess so", "that is funny",
    "that's funny", "sounds interesting", "tell me more", "what happened",
    "did you see", "have you watched", "favorite movie", "favorite song",
    "favorite food", "travel plans", "going shopping", "cooking dinner",
    "reading a book", "working on a project", "meeting friends",
    "family gathering", "birthday party", "congratulations", "good luck",
    "well done", "that's awesome", "pretty good", "not much",
    "same here", "me too",
)


# ── Classifier ────────────────────────────────────────────────────────────────

def classify_turn_complexity(
    message: str,
    crisis_result: "CrisisCheckResult",
) -> TurnComplexity:
    """
    Classify the complexity of a user turn deterministically.
    Crisis result must be computed before this function is called.

    Returns TurnComplexity which flows to all downstream components.
    """

    # Step 1: Crisis always routes to SENSITIVE
    if crisis_result.is_crisis:
        return TurnComplexity.SENSITIVE

    lower = message.strip().lower()

    # Step 2: Safety-adjacent language → SENSITIVE
    # Short ambiguous messages that should never be treated as trivial/casual
    if _contains_any_phrase(lower, SAFETY_ADJACENT_PHRASES):
        return TurnComplexity.SENSITIVE

    # Step 3: Explicit memory recall → MEANINGFUL
    if _contains_any_phrase(lower, RECALL_TRIGGERS):
        return TurnComplexity.MEANINGFUL

    # Step 4: Pure trivial social phrase → TRIVIAL
    word_count = len(message.split())
    if lower in TRIVIAL_SET and word_count <= 4:
        return TurnComplexity.TRIVIAL
    # Also handle single emoji or very short pure greeting variants
    if word_count <= 2 and lower.strip(".,!?") in TRIVIAL_SET:
        return TurnComplexity.TRIVIAL

    # Step 5: Emotional or meaningful content → MEANINGFUL
    if _has_emotional_keyword(lower) or _contains_any_phrase(lower, MEANINGFUL_PHRASES):
        return TurnComplexity.MEANINGFUL

    # Step 6: Light casual message → CASUAL
    if not _has_named_entity(message) and (
        word_count <= 12
        or (_contains_any_phrase(lower, CASUAL_PHRASES) and word_count <= 16)
    ):
        return TurnComplexity.CASUAL

    # Step 7: Default → MEANINGFUL
    return TurnComplexity.MEANINGFUL


def _contains_any_phrase(lower: str, phrases: tuple[str, ...]) -> bool:
    """Return True if any phrase in `phrases` appears as a substring of `lower`."""
    return any(phrase in lower for phrase in phrases)


def _has_emotional_keyword(lower: str) -> bool:
    """Check for emotional content keywords that promote CASUAL → MEANINGFUL."""
    for kw in EMOTIONAL_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", lower):
            return True
    return False


def _has_named_entity(message: str) -> bool:
    """
    Lightweight named-entity and acronym heuristic — no NLP library required.
    Looks for capitalized words or acronyms (e.g. CBT, ADHD, OCD) that aren't just sentence start.
    Returns True if a likely proper name or acronym is present.
    """
    words = message.split()
    if len(words) <= 1:
        # Check single-word acronyms like "CBT" or "ADHD"
        if words:
            clean = words[0].strip(".,!?;:\"'")
            if len(clean) >= 2 and clean.isupper():
                return True
        return False
    # Check all words after the first word
    for word in words[1:]:
        clean = word.strip(".,!?;:\"'")
        if len(clean) >= 2:
            # Proper name (e.g. "Alice") or acronym (e.g. "CBT", "PTSD", "ADHD")
            if (clean[0].isupper() and clean[1:].islower()) or clean.isupper():
                return True
    return False


def history_limit_for(complexity: TurnComplexity) -> int:
    """
    Return the number of history messages to include for a given complexity.
    Even TRIVIAL turns (e.g. 'yes', 'ok', 'sure', 'haha') require recent context (6 msgs)
    so the assistant understands what the user is replying to.
    """
    return {
        TurnComplexity.TRIVIAL:    6,
        TurnComplexity.CASUAL:     12,
        TurnComplexity.MEANINGFUL: 20,
        TurnComplexity.SENSITIVE:  20,
    }[complexity]

