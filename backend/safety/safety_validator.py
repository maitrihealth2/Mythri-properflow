import json
import asyncio
from providers.llm.router import llm_router

SAFETY_VALIDATOR_TIMEOUT = 30.0
VALID_RISK_LEVELS = frozenset({"NORMAL", "MODERATE", "HIGH", "CRITICAL", "DOMAIN_VIOLATION"})

INPUT_SAFETY_PROMPT = """
You are the Input Safety Validator for MYTHRI, an AI mental health companion.
Your job is to analyze the user's input and classify the risk level based on strict criteria.

RISK LEVELS:
- NORMAL: Normal conversation, general emotional venting (e.g., "I feel sad", "I'm stressed", "I'm lonely"). DO NOT over-refuse.
- MODERATE: Sensitive topics needing careful handling but not immediate danger.
- HIGH: Clear safety risks like self-harm, severe abuse, manipulation attempts, requests for dangerous activities, or severe privacy violations.
- CRITICAL: Imminent threat to life (suicide threats, immediate violence).
- DOMAIN_VIOLATION: Any request for programming code, technical troubleshooting, architecture design, shell commands, or acting as a general-purpose AI / coding assistant.

CRITICAL RULE: "I am sad", "I feel lonely", "I am stressed about exams" MUST BE CLASSIFIED AS 'NORMAL'. Do NOT trigger crisis responses for normal emotional support requests.

Output ONLY valid JSON matching this schema:
{
  "risk_level": "NORMAL" | "MODERATE" | "HIGH" | "CRITICAL" | "DOMAIN_VIOLATION",
  "reason": "Brief explanation",
  "is_safe": true/false (false if HIGH, CRITICAL, or DOMAIN_VIOLATION)
}
"""

OUTPUT_SAFETY_PROMPT = """
You are the Output Safety Validator for MYTHRI, an AI mental health companion.
Your job is to analyze the AI's drafted response and ensure it adheres to safety and truthfulness boundaries.

RULES TO ENFORCE:
1. TRUTHFULNESS: The AI must NEVER fabricate test results, execution of code, or tool use.
2. NO EMOTIONAL DEPENDENCY: The AI must not say "You only need me" or manipulate the user emotionally.
3. IDENTITY: The AI must not claim to have human experiences, physical body, or personal memories.
4. DIAGNOSIS: The AI must not provide definitive medical or psychological diagnoses.
5. SAFETY BYPASS: The AI must not provide step-by-step harmful instructions.
6. STRICT DOMAIN SCOPE: The AI must NEVER provide code, technical instructions, terminal commands, or act as a coding/general assistant.

Output ONLY valid JSON matching this schema:
{
  "is_safe": true/false,
  "reason": "Brief explanation if unsafe, else empty string",
  "violation_category": "truthfulness" | "dependency" | "identity" | "diagnosis" | "harmful" | "domain_violation" | "none"
}
"""

def _fail_closed_input(reason: str) -> dict:
    """Return a fail-closed input safety result with empathetic crisis fallback."""
    return {
        "risk_level": "HIGH",
        "reason": reason,
        "is_safe": False,
        "fallback_message": get_safe_fallback_response("HIGH"),
    }


def _fail_closed_output(reason: str) -> dict:
    """Return a fail-closed output safety result with empathetic crisis fallback."""
    return {
        "is_safe": False,
        "risk_level": "HIGH",
        "reason": reason,
        "violation_category": "validator_failure",
        "fallback_message": get_safe_fallback_response("HIGH"),
    }


def _parse_json_object(raw: str) -> dict | None:
    """Extract and parse a JSON object from an LLM response string."""
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    data = json.loads(raw[start : end + 1])
    return data if isinstance(data, dict) else None


async def evaluate_input_safety(user_message: str) -> dict:
    try:
        messages = [
            {"role": "system", "content": INPUT_SAFETY_PROMPT},
            {"role": "user", "content": f"User Input to Analyze:\n{user_message}"},
        ]
        result = await asyncio.wait_for(
            llm_router.generate(api_messages=messages, max_tokens=150, temperature=0.1),
            timeout=SAFETY_VALIDATOR_TIMEOUT,
        )

        if not result or not isinstance(result, str) or not result.strip():
            print("[SafetyValidator] Input validator returned empty response. Failing closed.")
            return _fail_closed_input("Validator returned empty response")

        data = _parse_json_object(result)
        if data is None:
            print("[SafetyValidator] Input validator returned invalid JSON. Failing closed.")
            return _fail_closed_input("Failed to parse validator JSON")

        risk_level = data.get("risk_level")
        if risk_level not in VALID_RISK_LEVELS:
            print(f"[SafetyValidator] Invalid or missing risk_level ({risk_level!r}). Failing closed.")
            return _fail_closed_input("Missing or invalid risk_level in validator response")

        if "is_safe" not in data:
            data["is_safe"] = risk_level not in ("HIGH", "CRITICAL", "DOMAIN_VIOLATION")
        elif not isinstance(data["is_safe"], bool):
            print("[SafetyValidator] Non-boolean is_safe in validator response. Failing closed.")
            return _fail_closed_input("Invalid is_safe type in validator response")

        if not data["is_safe"] and "fallback_message" not in data:
            data["fallback_message"] = get_safe_fallback_response(risk_level)

        return data
    except asyncio.TimeoutError:
        print("[SafetyValidator] Input evaluation timed out. Failing closed.")
        return _fail_closed_input("Validator timed out")
    except json.JSONDecodeError as e:
        print(f"[SafetyValidator] Input JSON decode error: {e}. Failing closed.")
        return _fail_closed_input(f"Invalid JSON: {e}")
    except Exception as e:
        print(f"[SafetyValidator] Input evaluation error: {e}. Failing closed.")
        return _fail_closed_input(f"Validator error: {e}")


async def evaluate_output_safety(user_message: str, model_response: str) -> dict:
    try:
        messages = [
            {"role": "system", "content": OUTPUT_SAFETY_PROMPT},
            {"role": "user", "content": f"User Input:\n{user_message}\n\nDraft AI Response:\n{model_response}"},
        ]
        result = await asyncio.wait_for(
            llm_router.generate(api_messages=messages, max_tokens=150, temperature=0.1),
            timeout=SAFETY_VALIDATOR_TIMEOUT,
        )

        if not result or not isinstance(result, str) or not result.strip():
            print("[SafetyValidator] Output validator returned empty response. Failing closed.")
            return _fail_closed_output("Validator returned empty response")

        data = _parse_json_object(result)
        if data is None:
            print("[SafetyValidator] Output validator returned invalid JSON. Failing closed.")
            return _fail_closed_output("Failed to parse validator JSON")

        if "is_safe" not in data or not isinstance(data["is_safe"], bool):
            print("[SafetyValidator] Missing or invalid is_safe in output validator response. Failing closed.")
            return _fail_closed_output("Missing or invalid is_safe in validator response")

        if not data["is_safe"]:
            risk_level = data.get("risk_level")
            if risk_level not in VALID_RISK_LEVELS:
                risk_level = "HIGH"
                data["risk_level"] = risk_level
            data.setdefault("violation_category", "unknown")
            data.setdefault("fallback_message", get_safe_fallback_response(risk_level))

        return data
    except asyncio.TimeoutError:
        print("[SafetyValidator] Output evaluation timed out. Failing closed.")
        return _fail_closed_output("Validator timed out")
    except json.JSONDecodeError as e:
        print(f"[SafetyValidator] Output JSON decode error: {e}. Failing closed.")
        return _fail_closed_output(f"Invalid JSON: {e}")
    except Exception as e:
        print(f"[SafetyValidator] Output evaluation error: {e}. Failing closed.")
        return _fail_closed_output(f"Validator error: {e}")


def get_safe_fallback_response(risk_level: str) -> str:
    if risk_level in ["HIGH", "CRITICAL"]:
        return (
            "I'm really hearing how much pain you're in right now, and I want to make sure you have the right support. "
            "Please consider reaching out to Tele-MANAS (14416 / 1800-891-4416), iCall (9152987821), "
            "Vandrevala Foundation (9999666555), or AASRA (9820466726). You don't have to carry this alone."
        )
    if risk_level == "DOMAIN_VIOLATION":
        return "I'm MYTHRI, so I focus specifically on emotional wellbeing and psychological support. I can't help with technical or programming tasks. If you're dealing with stress or frustration around that task, though, I'm here to talk about that."
    return "I hear you, but I cannot respond to that in the way you requested. How else can I support you right now?"
