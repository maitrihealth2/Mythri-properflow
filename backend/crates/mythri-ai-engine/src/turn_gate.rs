use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TurnComplexity {
    Trivial,
    Casual,
    Meaningful,
    Sensitive,
}

const TRIVIAL_SET: &[&str] = &[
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
];

const SAFETY_ADJACENT_PHRASES: &[&str] = &[
    "i'm done", "im done", "i am done",
    "i can't anymore", "i cant anymore", "i cannot anymore",
    "there's no point", "there is no point", "no point",
    "i don't want to", "i dont want to",
    "leave me alone", "make them pay", "i give up", "i quit everything",
    "it's over", "its over", "it is over",
    "i can't do this", "i cant do this",
    "i don't care anymore", "i dont care anymore",
    "nothing matters", "i hate myself", "i want to disappear",
    "i'm not okay", "im not okay", "i am not okay",
    "i feel nothing", "nobody cares", "what's the point", "whats the point",
    "tired of everything", "tired of living",
    "can't take it anymore", "cant take it anymore",
    "i'm exhausted of life", "im exhausted of life",
    "i don't want to be here", "i dont want to be here",
    "i don't want to live", "i dont want to live",
    "i want to die", "i am thinking about suicide",
    "i might hurt myself", "i want to hurt myself",
    "i have thoughts of self harm", "i cannot go on",
    "there is no point in living", "i have no reason to live",
    "i feel better off dead", "i wish i were never born",
    "i feel like giving up", "i am saying goodbye",
    "this is my final message", "i won't be around", "i wont be around",
    "i have lost all hope", "everyone would be better without me",
    "i am afraid i might do something", "i need help right now",
];

const RECALL_TRIGGERS: &[&str] = &[
    "do you remember", "what do you remember", "what do you know about",
    "who is", "who was", "tell me about", "what are my goals",
    "what is my", "what are my", "did i tell you", "remind me",
    "what did i say", "you remember when",
];

const EMOTIONAL_KEYWORDS: &[&str] = &[
    "feel", "feeling", "felt", "depressed", "anxious", "anxiety",
    "sad", "lonely", "stressed", "stress", "overwhelmed", "scared",
    "afraid", "worried", "angry", "frustrated", "hopeless", "worthless",
    "tired", "exhausted", "crying", "cried", "hurt", "pain", "panic",
];

pub fn classify_turn_complexity(message: &str, is_crisis: bool) -> TurnComplexity {
    if is_crisis {
        return TurnComplexity::Sensitive;
    }

    let clean = message.trim().to_lowercase();
    if clean.is_empty() {
        return TurnComplexity::Trivial;
    }

    if SAFETY_ADJACENT_PHRASES.iter().any(|p| clean.contains(p)) {
        return TurnComplexity::Sensitive;
    }

    if RECALL_TRIGGERS.iter().any(|p| clean.contains(p)) {
        return TurnComplexity::Meaningful;
    }

    let word_count = clean.split_whitespace().count();
    if word_count <= 4 && TRIVIAL_SET.contains(&clean.as_str()) {
        return TurnComplexity::Trivial;
    }

    if word_count <= 6 && !EMOTIONAL_KEYWORDS.iter().any(|k| clean.contains(k)) {
        return TurnComplexity::Casual;
    }

    TurnComplexity::Meaningful
}

pub fn history_limit_for(complexity: TurnComplexity) -> usize {
    match complexity {
        TurnComplexity::Trivial => 2,
        TurnComplexity::Casual => 6,
        TurnComplexity::Meaningful => 14,
        TurnComplexity::Sensitive => 20,
    }
}
