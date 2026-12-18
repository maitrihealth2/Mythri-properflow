import re
import os
import httpx
import asyncio
from dataclasses import dataclass
from dotenv import load_dotenv
import pathlib

_BASE = pathlib.Path(__file__).resolve().parent.parent.parent
load_dotenv(_BASE / ".env")
load_dotenv(_BASE / ".env.local", override=True)
HF_TOKEN = os.getenv("HUGGINGFACE_TOKEN") or os.getenv("HF_TOKEN")
HF_MODEL = "SamLowe/roberta-base-go_emotions"
HF_INFERENCE_URL = os.getenv(
    "HF_INFERENCE_URL",
    f"https://router.huggingface.co/hf-inference/models/{HF_MODEL}",
)
HF_API_TIMEOUT_SECONDS = float(os.getenv("HF_API_TIMEOUT_SECONDS", "3.0"))
HF_API_DISABLED = False

_emotion_pipeline = None
_transformers_checked = False


def _is_low_memory_mode() -> bool:
    """
    Use remote HF Inference API + lexical fallback instead of local PyTorch/Transformers
    when running on Render, in explicit low-memory mode, or by default unless
    ENABLE_LOCAL_EMOTION_MODEL=true is set.
    """
    if os.getenv("RENDER", "").strip().lower() == "true":
        return True
    if os.getenv("LOW_MEMORY_MODE", "").strip().lower() == "true":
        return True
    return os.getenv("ENABLE_LOCAL_EMOTION_MODEL", "").strip().lower() != "true"


def get_emotion_pipeline():
    global _emotion_pipeline, _transformers_checked
    if _is_low_memory_mode():
        return "DISABLED_LOW_MEMORY"
    if _emotion_pipeline is None and not _transformers_checked:
        _transformers_checked = True
        try:
            from transformers import pipeline
            print(f"[HF Emotion] Loading local transformers pipeline for {HF_MODEL}...")
            _emotion_pipeline = pipeline("text-classification", model=HF_MODEL, top_k=1)
            print("[HF Emotion] Transformers pipeline loaded successfully.")
        except ImportError:
            print("[HF Emotion] 'transformers' not installed. Using built-in high-performance emotion engine.")
            _emotion_pipeline = "NOT_INSTALLED"
        except Exception as e:
            print(f"[HF Emotion] Could not initialize transformers pipeline ({e}). Using built-in emotion engine.")
            _emotion_pipeline = "FAILED"
    return _emotion_pipeline


def preload_models():
    """Initializes the emotion detection engine (no-op in low-memory mode)."""
    if _is_low_memory_mode():
        print("[HF Emotion] Low-memory mode active; skipping local RoBERTa preload (using HF Inference API / lexical fallback).")
        return
    get_emotion_pipeline()

EMOTION_KEYWORDS = {
    "Admiration": ["admire", "impress", "respect", "amazing", "wow", "brilliant", "admiration", "arputham", "adbhutam"],
    "Amusement": ["funny", "hilarious", "laugh", "haha", "lol", "lmao", "amused", "joke", "sirippu", "navvu"],
    "Anger": ["angry", "mad", "furious", "pissed", "hate", "gussa", "kopam", "kovam", "anger", "rage"],
    "Annoyance": ["annoyed", "irritating", "bothering", "frustrated", "fed up", "chiraaku", "erichal", "annoyance"],
    "Approval": ["approve", "agree", "perfect", "good idea", "exactly", "yes", "sahi", "sari", "correct"],
    "Caring": ["care", "worry about", "support", "here for you", "sympathy", "caring", "fikr"],
    "Confusion": ["confused", "lost", "don't understand", "huh", "what do you mean", "confusion", "ulappal"],
    "Curiosity": ["curious", "wonder", "why", "how", "interesting", "curiosity", "aacharyam"],
    "Desire": ["want", "wish", "need", "crave", "desire", "chah", "aasai", "korika"],
    "Disappointment": ["disappointed", "let down", "bummer", "sadly", "unfortunate", "niraasa", "ematram"],
    "Disapproval": ["disapprove", "disagree", "bad idea", "no way", "terrible", "disapproval", "manzoor nahi"],
    "Disgust": ["disgusting", "gross", "ew", "nasty", "sickening", "yuck", "disgust", "chi", "assehyam"],
    "Embarrassment": ["embarrassed", "awkward", "humiliated", "cringe", "ashamed", "sharam", "avamanam"],
    "Excitement": ["excited", "thrilled", "can't wait", "pumped", "yay", "excitement", "utsaha", "kushi"],
    "Fear": ["fear", "scared", "terrified", "panic", "dread", "darr", "bayam", "bhayam"],
    "Gratitude": ["thank you", "thanks", "grateful", "appreciate", "blessed", "shukriya", "nandri", "dhanyavadalu"],
    "Grief": ["grief", "loss", "mourn", "devastated", "heartbroken", "passed away", "shok", "maranam"],
    "Joy": ["joy", "happy", "glad", "delighted", "khush", "santhosham", "magizhchi", "aanandam"],
    "Love": ["love", "adore", "affection", "pyaar", "kadhal", "prema", "anbu"],
    "Nervousness": ["nervous", "anxious", "worried", "uneasy", "tension", "chinta", "kavalai"],
    "Optimism": ["optimistic", "hopeful", "looking forward", "positive", "confident", "asha"],
    "Pride": ["proud", "accomplished", "achievement", "success", "garv", "perumai", "garvam"],
    "Realization": ["realize", "oh", "figured out", "makes sense", "now I see", "samajh aaya"],
    "Relief": ["relieved", "phew", "thank god", "safe", "glad that's over", "rahat", "nimmadhi"],
    "Remorse": ["remorse", "sorry", "guilty", "regret", "apologize", "my fault", "pachchatapam"],
    "Sadness": ["sad", "depressed", "unhappy", "cry", "tears", "udaas", "dukh", "sadness", "sogam"],
    "Surprise": ["surprise", "shocked", "wow", "unexpected", "omg", "hairani", "aacharyam"],
    "Neutral": ["okay", "alright", "fine", "nothing", "whatever", "theek", "sari"],
}

EMOTION_EMOJI = {
    "Admiration": "🤩", "Amusement": "😂", "Anger": "😡", "Annoyance": "😒",
    "Approval": "👍", "Caring": "🤗", "Confusion": "😕", "Curiosity": "🤔",
    "Desire": "🤤", "Disappointment": "😞", "Disapproval": "👎", "Disgust": "🤢",
    "Embarrassment": "😳", "Excitement": "🤩", "Fear": "😨", "Gratitude": "🙏",
    "Grief": "😭", "Joy": "😄", "Love": "❤️", "Nervousness": "😰",
    "Optimism": "🤞", "Pride": "😌", "Realization": "💡", "Relief": "😮‍💨",
    "Remorse": "😔", "Sadness": "😢", "Surprise": "😲", "Neutral": "😐",
    "Crisis": "🚨"
}

# Mapping GoEmotions (28 labels) directly to their Capitalized UI Categories
GO_EMOTIONS_MAP = {
    "admiration": "Admiration", "amusement": "Amusement", "anger": "Anger", 
    "annoyance": "Annoyance", "approval": "Approval", "caring": "Caring",
    "confusion": "Confusion", "curiosity": "Curiosity", "desire": "Desire",
    "disappointment": "Disappointment", "disapproval": "Disapproval", "disgust": "Disgust",
    "embarrassment": "Embarrassment", "excitement": "Excitement", "fear": "Fear",
    "gratitude": "Gratitude", "grief": "Grief", "joy": "Joy", "love": "Love",
    "nervousness": "Nervousness", "optimism": "Optimism", "pride": "Pride",
    "realization": "Realization", "relief": "Relief", "remorse": "Remorse",
    "sadness": "Sadness", "surprise": "Surprise", "neutral": "Neutral"
}

@dataclass
class EmotionResult:
    label: str          # e.g. "Anxiety"
    emoji: str          # e.g. "😰"
    score: float        # confidence
    raw_label: str      # internal label

def detect_emotion_heuristic(text: str) -> EmotionResult:
    """Keyword-based fallback for low latency."""
    lower = text.lower().strip()
    counts = {label: 0 for label in EMOTION_KEYWORDS.keys()}
    for label, keywords in EMOTION_KEYWORDS.items():
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw)}\b", lower):
                counts[label] += 1
    
    best_label = "Neutral"
    max_count = 0
    for label, count in counts.items():
        if count > max_count:
            max_count = count; best_label = label
            
    score = min(max_count * 0.4 + 0.5, 1.0) if max_count > 0 else 0.0
    return EmotionResult(best_label, EMOTION_EMOJI.get(best_label, "😐"), score, best_label.lower())


def _parse_hf_top_match(results) -> dict | None:
    """Extract top {label, score} dict from HF pipeline or Inference API payload."""
    if isinstance(results, list) and results:
        first = results[0]
        if isinstance(first, list) and first:
            return max(first, key=lambda item: float(item.get("score", 0.0)))
        if isinstance(first, dict) and "label" in first:
            return max(results, key=lambda item: float(item.get("score", 0.0)))
    return None


async def _detect_emotion_hf_api(text: str, token: str) -> EmotionResult | None:
    """Call HuggingFace Inference API with a short timeout; return None on fallback."""
    global HF_API_DISABLED
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=HF_API_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                HF_INFERENCE_URL,
                headers=headers,
                json={"inputs": text[:512]},
            )
        if resp.status_code in (401, 403, 410):
            print(f"[HF Emotion API] Permanent status {resp.status_code}; disabling remote API calls.")
            HF_API_DISABLED = True
            return None
        if resp.status_code != 200:
            return None
        top_match = _parse_hf_top_match(resp.json())
        if not top_match:
            return None
        hf_label = str(top_match.get("label", "neutral")).lower()
        score = float(top_match.get("score", 0.0))
        category = GO_EMOTIONS_MAP.get(hf_label, "Neutral")
        return EmotionResult(
            label=category,
            emoji=EMOTION_EMOJI.get(category, "😐"),
            score=score,
            raw_label=hf_label,
        )
    except Exception:
        return None


async def detect_emotion(text: str) -> EmotionResult:
    """
    Main entry point — HF Inference API (low-memory default) or local pipeline
    (when ENABLE_LOCAL_EMOTION_MODEL=true), with zero-RAM lexical fallback.
    """
    if not text or not text.strip():
        return EmotionResult("Neutral", "😐", 0.0, "neutral")

    token = os.getenv("HUGGINGFACE_TOKEN") or os.getenv("HF_TOKEN") or HF_TOKEN

    if _is_low_memory_mode():
        if token and not HF_API_DISABLED:
            api_result = await _detect_emotion_hf_api(text, token)
            if api_result is not None:
                return api_result
        return detect_emotion_heuristic(text)

    if not token or HF_API_DISABLED:
        return detect_emotion_heuristic(text)

    try:
        pipe = await asyncio.to_thread(get_emotion_pipeline)

        if pipe and pipe not in ("FAILED", "NOT_INSTALLED", "DISABLED_LOW_MEMORY"):
            results = await asyncio.to_thread(pipe, text)
            top_match = _parse_hf_top_match(results)
            if top_match:
                hf_label = str(top_match["label"]).lower()
                score = float(top_match["score"])
                category = GO_EMOTIONS_MAP.get(hf_label, "Neutral")
                print(f"[Local HF Emotion] Detected '{hf_label}' -> '{category}' ({score:.2f})")
                return EmotionResult(
                    label=category,
                    emoji=EMOTION_EMOJI.get(category, "😐"),
                    score=score,
                    raw_label=hf_label,
                )
    except Exception as e:
        print(f"[Local HF Emotion] Unexpected error: {e}, falling back.")

    return detect_emotion_heuristic(text)

if __name__ == "__main__":
    # Test cases
    tests = [
        "I am so stressed about my exams",
        "I feel lonely and sad",
        "Mujhe bahut gussa aa raha hai",
        "I had a great day!",
        "Normal sentence here.",
    ]
    print("Testing locally...")
    for t in tests:
        # Note: Local test needs to run loop
        loop = asyncio.get_event_loop()
        res = loop.run_until_complete(detect_emotion(t))
        print(f"{res.emoji} {res.label:8} | {t}")
