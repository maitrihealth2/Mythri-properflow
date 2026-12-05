# Mythri Backend — Algorithms, Constants, Weights & Rationale Audit

> **Honest Provenance Note:**  
> None of the numeric weights, thresholds, or confidence scores in this codebase are taken from a specific peer-reviewed academic paper. They are **MVP engineering heuristics** built on well-known mathematical patterns (weighted linear sums, exponential time decay, Exponential Moving Averages, and rule-based priority routing), hand-tuned for Mythri's mental-health domain. The only external research-backed taxonomy/model referenced is **GoEmotions** (`SamLowe/roberta-base-go_emotions`, Google Research) in `emotion_detector.py`.

---

## 1. Support Decision Router
**File:** `backend/modules/consultation/support_router.py` (`route()`)

| Value / Rule | Where | Basis & Algorithm | Reason It Was Chosen |
| :--- | :--- | :--- | :--- |
| `confidence = 1.0` (`ESCALATE`) | `L38` | Deterministic priority rule (`is_crisis == True`) | Crisis keyword/pattern match is treated as 100% certain escalation override. |
| `confidence = 0.95` (`ESCALATE`) | `L81` | Deterministic rule (`risk in ("high", "imminent")`) | Slightly below `1.0` to distinguish LLM-assessed high risk from deterministic crisis triggers. |
| `confidence = 0.85` (`GROUND`) | `L102` | Rule-based strategy + emotion/pattern mapping | Assessor asked to ground and no exercise is active; high confidence, below safety escalations. |
| `confidence = 0.80` (`PROPOSE_EXERCISE`) | `L111` | Rule-based strategy pass-through | Lower confidence because the user hasn't accepted the exercise proposal yet. |
| `confidence = 0.90` (`TALK`) | `L119` | Default fallback route | Standard conversational mode when no escalation or grounding is needed. |
| `intensity > 0.8` | `L93` | Threshold heuristic on normalized `[0.0, 1.0]` emotion intensity | High-intensity distress defaults to `GROUNDING` even if specific panic/rumination keywords aren't matched. |

*Note: These `confidence` numbers are metadata labels on `SupportDecision` — they are not derived from a probabilistic classifier or paper.*

---

## 2. Turn Gate & Consultation Pipeline
**Files:** `backend/modules/consultation/turn_gate.py`, `backend/modules/consultation/api.py`, `backend/rag/brain/analyst.py`

| Value / Rule | Where | Basis & Algorithm | Reason It Was Chosen |
| :--- | :--- | :--- | :--- |
| `word_count <= 4` (`TRIVIAL_SET`), `<= 2` (punct-stripped) | `turn_gate.py:L135-L138` | Deterministic length + exact-set filter | Prevents long messages that happen to start with a greeting from being misclassified as trivial. |
| `word_count <= 12` (`CASUAL`) | `turn_gate.py:L142` | Length + absence of `EMOTIONAL_KEYWORDS` & `_has_named_entity()` | Short non-emotional messages (~1–2 clauses) skip heavy RAG/assessor work without risking missed emotional disclosures. |
| `history_limit_for`: `TRIVIAL=6`, `CASUAL=12`, `MEANINGFUL=20`, `SENSITIVE=20` | `turn_gate.py:L199-L210` | Tiered sliding context window | Keeps recent 3 turns (`6` msgs) even for `"ok"`/`"yes"` so the model knows what the user is replying to; caps deeper turns at `20` messages for prompt budget. |
| `baseline_distress > 0.1` / `> 0.5` | `consultation/api.py:L351-L352` | Heuristic thresholds on `[0.0, 1.0]` EMA distress | Ignores near-zero noise (`<= 0.1`) in `TRIVIAL` compact context; flags `> 0.5` as `"elevated"`. |
| `skip_assessor` word counts (`<= 2`, `<= 4`, `<= 6`) | `analyst.py:L42-L46` | Deterministic pre-LLM filter | Skips expensive assessor LLM calls on pure acks, greetings, and smalltalk unless an exercise or non-Low risk is active. |
| Turn cadence (`% 5 == 0`, `% 4 == 0`) | `consultation/api.py:L715-L719` | Modulo turn-gating | Spreads background LLM calls (persona update every 5 turns, living context/summary every 4 turns) to avoid per-turn cost/latency. |
| `session.risk_score = 1.0` | `consultation/api.py:L243` | Binary crisis saturation on `[0.0, 1.0]` scale | Marks confirmed crisis sessions at maximum risk. |

---

## 3. Memory — Context Relevance Selection Engine (CRSE)
**File:** `backend/modules/memory/context_relevance.py`

### 3.1 Scoring Formula (`ContextItemScorer.score`, `L162-L215`)
**Algorithm:** Weighted linear combination clamped to `[0.0, 1.0]`:
$$\text{score} = 0.40 \cdot \text{entity\_match} + 0.25 \cdot \text{topic\_overlap} + 0.20 \cdot \text{emotion\_match} + 0.10 \cdot \text{importance} + 0.05 \cdot \text{recency}$$

| Factor / Value | Weight / Score | Basis & Rationale |
| :--- | :--- | :--- |
| `entity_match` | **0.40** (sub-scores: `1.0` substring, `0.70` token) | Highest weight because mentioning a specific person/entity (e.g. a friend's name) is the strongest signal that a stored relationship/fact is directly relevant right now. |
| `topic_overlap` | **0.25** | Second highest: matching domain keywords (`academic`, `work`, `relationship`, etc.) or `len >= 3` content terms grounds the reply in the active subject. |
| `emotion_match` | **0.20** (sub-scores: `1.0` exact word, `0.75` emotion-group field) | Ensures emotional triggers/trends surface when the user expresses matching affect, without overpowering factual entity/topic matches. |
| `importance` | **0.10** | Field-level prior (e.g. `session_summary=0.85`, `presenting_problem=0.80`, `relationships=0.75`, `goals=0.70`, `emotional_triggers=0.65`, `personal_facts=0.60`, `habits=0.40`, `preferences=0.30`). |
| `recency` | **0.05** + `position_boost` up to `0.30` (`(8 - idx) * 0.04`) | Gentle tie-breaker favoring newer items (`session_summary` starts at `0.95` decaying by `0.10`; list items in top 8 get a decaying boost). |

### 3.2 Mode Thresholds (`THRESHOLD_BY_MODE`, `L342-L350`)
| Mode | Threshold | Rationale |
| :--- | :--- | :--- |
| `EXPLICIT_RECALL` | `0.00` | User explicitly asked *"do you remember..."* — pass all memories so nothing is missed. |
| `TOPIC_FOCUSED` | `0.15` | Permissive threshold so domain-relevant facts pass easily (plus direct keyword bypass). |
| `ENTITY_FOCUSED` | `0.20` | Low threshold when named entities are present. |
| `ASKING_FOR_ADVICE` | `0.25` | Balanced filter for goals and situational facts. |
| `GOAL_FOCUSED` | `0.25` | Balanced filter for goal-related context. |
| `GENERAL` | `0.25` | Default balanced cutoff. |
| `EMOTIONAL` | `0.30` | Stricter for unrelated trivia, while `emotional_triggers`, `emotional_trend`, and `relationships` bypass the threshold. |

*Note: `session_summary` always bypasses thresholds (`L399-L400`) to preserve short-term conversational continuity, and `preferences` additionally requires `score >= 0.25` (`L451`).*

---

## 4. Memory — Legacy/Parallel Pipeline (`ranking.py`, `attention.py`, `policies.py`, `short_term.py`)
*(Loaded via `MemoryManager`; `ranking.py` / `attention.py` are parallel to CRSE, while `policies.py` and `short_term.py` support the write path.)*

| Component | Values | Basis & Algorithm | Rationale |
| :--- | :--- | :--- | :--- |
| `RankingWeights` (`ranking.py:L26-L34`) | `recency=0.15`, `importance=0.20`, `confidence=0.15`, `topic=0.20`, `emotion=0.10`, `preference=0.10`, `goal=0.05`, `access=0.05`, `min_threshold=0.30` (`0.15` on recall) | Normalized weighted sum | Balances semantic topic & importance (`0.20` each) with recency/confidence (`0.15` each) and softer personal signals (`0.05–0.10`). |
| Recency decay (`ranking.py:L243-L251`) | `math.exp(-delta_days / 7.0)` | **Exponential time decay** ($\tau = 7$ days) | Standard forgetting-curve / exponential-decay pattern so week-old items drop to $e^{-1} \approx 0.368$ of fresh recency. |
| `TokenBudget` (`attention.py:L23-L26`) | `max_total_tokens=1500`; `foreground=0.50`, `supporting=0.30`, `background=0.20` | Proportional budget partitioning | Allocates half the memory budget to primary foreground context and splits the rest between supporting and background tiers. |
| `PRIORITY_MULTIPLIERS` (`attention.py:L74-L79`) | `CRITICAL=1.50`, `HIGH=1.25`, `MEDIUM=1.00`, `LOW=0.75` | Linear tier scaling | Boosts critical/high-tier items above medium/low items during greedy token packing. |
| `MemoryQualityPolicy` (`policies.py:L28-L57`) | `MIN_CHARACTER_LENGTH=6`, `MIN_WORD_COUNT=2`, `confidence >= 0.70` | Rule-based quality gate | Prevents saving noise (`"ok"`, `"hi"`) or low-confidence LLM guesses into long-term memory. |
| `short_term.py:L121` | `~4 chars per token` | Standard English BPE rough heuristic | Fast zero-dependency token estimate when `tiktoken` isn't invoked. |

---

## 5. AI Engine (`baseline_engine.py`, `ranking_algorithm.py`, `concern_tracker.py`)

| File | Formula / Values | Basis & Algorithm | Rationale |
| :--- | :--- | :--- | :--- |
| `baseline_engine.py:L39` | `overall_deviation = (distress_dev * 1.5) + (arousal_dev * 0.5) - (engagement_dev * 0.5)` | Weighted heuristic delta | Weights distress increase 3x higher than arousal; increased engagement is treated as a protective/positive offset (`-0.5`). |
| `baseline_engine.py:L49-L58` | `updated = (new_value * 0.1) + (current_baseline * 0.9)` (`weight=0.1`) | **Exponential Moving Average (EMA)** | Smooths user baseline over ~10 turns so a single bad message doesn't permanently skew their historical norm. |
| `ranking_algorithm.py:L27-L37` | `risk_multiplier = max(1.0, concern.risk * 5)`<br>`score = intensity * distress * sensitivity * recurrence * relevance * risk_multiplier` | Multiplicative severity scoring | Forces any high-risk concern (`risk > 0.2`) to dominate priority; clamping at `1.0` prevents low-risk concerns from zeroing out the product. |
| `concern_tracker.py:L45-L67` | `diff > 0.2` → `WORSENING`, `< -0.2` → `IMPROVING`, top `5` themes | Thresholded delta + LRU cap | Avoids flip-flopping status on tiny distress fluctuations (`±0.2` deadband) and caps stored themes at `5` to prevent bloat. |

---

## 6. RAG, Emotion & Security

| File | Values | Basis & Algorithm | Rationale |
| :--- | :--- | :--- | :--- |
| `emotion_detector.py:L13, L117` | Model: `SamLowe/roberta-base-go_emotions`; fallback score: `min(max_count * 0.4 + 0.5, 1.0)` | **GoEmotions** (28-label taxonomy) + keyword count heuristic | Maps 1 matched keyword to `0.9` (`1 * 0.4 + 0.5`), `2+` keywords to `1.0`, and `0` keywords to `0.0` (`Neutral`). |
| `retriever.py:L46` | `n_results = 3` | Top-$k$ ChromaDB vector similarity | Injects the 3 most relevant therapy chunks without crowding the prompt. |
| `sentinel.py:L11-L23` | `THREAT_WEIGHTS`: `RATE_LIMIT=10`, `LOGIN_FAILED=15`, `PROMPT_INJECTION=25`, `ADMIN_LOGIN_FAILED=35`, `PATH_TRAVERSAL=40`, `SQLI=40`, `TOKEN_REUSE=60`; `QUARANTINE=50` (15m), `CRITICAL=100` (60m), `WINDOW=900s` | **Weighted sliding-window anomaly scoring** | Single token-replay (`60 >= 50`) or 2 probe attacks (`80 >= 50`) immediately trigger a 15-minute quarantine; `4` failed logins (`60 >= 50`) quarantine brute-force IPs. |
| `token_counter.py:L29` | `len(text) // 4` fallback | Heuristic when `tiktoken` (`cl100k_base`) unavailable | Standard ~4 chars/token approximation for English text. |
