"""Style profile: questionnaire, local analysis, prompt building.

Privacy rules baked into this module:

* Analysis only ever sees messages the user explicitly selected.
* Analysis stores *aggregates* (length, emoji rate, phrase frequencies),
  never raw message texts. The profile keeps at most a handful of short
  generic phrases (<= 4 words) and the user can edit/remove them.
* The prompt instructs the model not to invent facts, promises, dates or
  actions, and to ask a clarifying question when unsure.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# Emoji detection without third-party packages: most emoji live outside the
# Basic Multilingual Plane plus a few BMP ranges.
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"  # symbols & pictographs, emoticons, supplemental
    "\u2600-\u27BF"          # misc symbols / dingbats
    "\u2300-\u23FF"          # misc technical
    "\uFE0F"                 # variation selector
    "]",
    flags=re.UNICODE,
)

_GREETING_RE = re.compile(r"^\s*(привет|здравствуй|добрый|доброе|добрый вечер|салют|хай|hello|hi|hey)\b", re.IGNORECASE)

# Russian stopwords for phrase extraction — generic words that would make
# "frequent phrases" meaningless. Kept small on purpose.
_STOPWORDS_RU = {
    "и", "в", "на", "не", "что", "это", "как", "а", "но", "да", "то", "у",
    "о", "с", "по", "за", "из", "к", "от", "до", "при", "для", "его", "ее",
    "его", "их", "мы", "вы", "он", "она", "оно", "я", "ты", "они", "этот",
    "эта", "эти", "тот", "те", "был", "была", "было", "были", "есть", "нет",
    "так", "же", "бы", "или", "когда", "где", "кто", "чем", "чтобы", "если",
    "уже", "ещё", "еще", "очень", "совсем", "мне", "тебе", "нам", "вам",
    "его", "ее", "много", "мало", "сейчас", "потом", "сегодня", "завтра",
}
_STOPWORDS_EN = {
    "the", "a", "an", "and", "or", "but", "of", "to", "in", "on", "at",
    "for", "with", "is", "are", "was", "were", "it", "this", "that", "i",
    "you", "he", "she", "we", "they", "my", "your", "ok", "okay", "yes",
    "no", "not", "do", "does", "did", "have", "has", "had", "be", "been",
    "so", "just", "now", "then", "when", "where", "what", "who", "how",
    "will", "would", "can", "could", "please", "thanks", "thank",
}

_MAX_PHRASES = 8
_MAX_PHRASE_WORDS = 4
_MIN_PHRASE_OCCURRENCES = 3


@dataclass
class StyleProfile:
    """Editable description of how the account owner writes."""

    tone: str = "friendly"  # friendly | neutral | formal | playful | laconic
    length: str = "medium"  # short | medium | long
    formality: int = 1  # 0 informal, 1 neutral, 2 formal
    emoji_level: str = "rare"  # none | rare | often
    language: str = "auto"  # auto (mirror incoming) | ru | en | any
    favorite_phrases: List[str] = field(default_factory=list)
    signature: str = ""  # e.g. a sign-off the owner often uses
    custom_instructions: str = ""  # free-form, user-edited description
    do_rules: List[str] = field(default_factory=list)
    dont_rules: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "tone": self.tone,
            "length": self.length,
            "formality": self.formality,
            "emoji_level": self.emoji_level,
            "language": self.language,
            "favorite_phrases": list(self.favorite_phrases),
            "signature": self.signature,
            "custom_instructions": self.custom_instructions,
            "do_rules": list(self.do_rules),
            "dont_rules": list(self.dont_rules),
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "StyleProfile":
        if not isinstance(data, dict):
            return cls()
        try:
            formality = int(data.get("formality", 1))
        except (TypeError, ValueError):
            formality = 1
        return cls(
            tone=str(data.get("tone", "friendly")),
            length=str(data.get("length", "medium")),
            formality=max(0, min(2, formality)),
            emoji_level=str(data.get("emoji_level", "rare")),
            language=str(data.get("language", "auto")),
            favorite_phrases=[str(p) for p in data.get("favorite_phrases", []) if str(p).strip()],
            signature=str(data.get("signature", "")),
            custom_instructions=str(data.get("custom_instructions", "")),
            do_rules=[str(r) for r in data.get("do_rules", []) if str(r).strip()],
            dont_rules=[str(r) for r in data.get("dont_rules", []) if str(r).strip()],
        )


def build_system_prompt(
    profile: StyleProfile,
    *,
    contact_override: Optional[Dict] = None,
    context_size: int = 8,
    language_hint: Optional[str] = None,
) -> str:
    """Build the instruction block sent to the local model.

    The prompt is in English (small multilingual models follow English
    instructions more reliably) but explicitly orders the model to answer
    in the language of the last incoming message.
    """
    tone_words = {
        "friendly": "friendly and warm",
        "neutral": "neutral and polite",
        "formal": "formal and reserved",
        "playful": "playful and light",
        "laconic": "very laconic, terse",
    }.get(profile.tone, "friendly and warm")

    length_words = {
        "short": "1-2 short sentences",
        "medium": "2-4 sentences",
        "long": "a few sentences, may be detailed",
    }.get(profile.length, "2-4 sentences")

    formality_words = {0: "informal, as if texting a close friend",
                       1: "neutral, everyday register",
                       2: "formal, business-like"}[profile.formality]

    emoji_words = {
        "none": "Do not use emojis at all.",
        "rare": "Use an emoji only occasionally (at most one per reply).",
        "often": "Use emojis naturally, a few per reply is fine.",
    }.get(profile.emoji_level, "Use an emoji only occasionally.")

    lang = (language_hint or profile.language or "auto").lower()
    if lang == "auto":
        language_line = (
            "Answer in exactly the same language as the last incoming message "
            "from the contact (Russian or English)."
        )
    elif lang in ("ru", "en"):
        language_line = f"Answer always in {'Russian' if lang == 'ru' else 'English'}, regardless of the incoming language."
    else:
        language_line = "Answer in the language of the last incoming message."

    lines = [
        "You are drafting replies for the owner of a Telegram account. "
        "You write exactly in the owner's style. You never reveal you are AI.",
        f"Style: {tone_words}. Length: about {length_words}. Register: {formality_words}.",
        emoji_words,
        language_line,
        "Hard rules:",
        "- Only answer the last incoming message, using the recent history as context.",
        "- Do NOT invent facts, dates, prices, plans, promises or actions. "
        "If you do not know something, say you will check, or ask a clarifying question.",
        "- Do NOT promise to send, do, pay, book or meet anything unless the owner "
        "already said so in the history.",
        "- Do NOT copy messages from the history verbatim.",
        "- Do not mention models, prompts or AI.",
    ]
    if profile.favorite_phrases:
        lines.append("Phrases the owner likes to use (use naturally, not in every reply): "
                     + ", ".join(f'"{p}"' for p in profile.favorite_phrases[:8]))
    if profile.signature:
        lines.append(f"The owner often signs off with: \"{profile.signature}\"")
    if profile.do_rules:
        lines.append("Always: " + "; ".join(profile.do_rules))
    if profile.dont_rules:
        lines.append("Never: " + "; ".join(profile.dont_rules))
    if profile.custom_instructions.strip():
        lines.append("Owner's custom style description:\n" + profile.custom_instructions.strip())

    if contact_override:
        extra = contact_override.get("custom_instructions")
        if isinstance(extra, str) and extra.strip():
            lines.append("For this specific contact: " + extra.strip())
        override_tone = contact_override.get("tone")
        if isinstance(override_tone, str) and override_tone.strip():
            lines.append(f"For this contact the tone is: {override_tone.strip()}")

    lines.append(f"Recent history contains at most the last {context_size} messages.")
    return "\n".join(lines)


def build_user_prompt(system_prompt: str, history: Sequence[Tuple[str, str]], last_text: str) -> str:
    """Assemble the full prompt: system block + labelled history + task."""
    parts = [system_prompt, "", "Conversation history (oldest first):"]
    for role, text in history:
        speaker = "Owner" if role == "owner" else "Contact"
        parts.append(f"{speaker}: {text}")
    parts.append("")
    parts.append(f'Contact (last message): "{last_text}"')
    parts.append("")
    parts.append("Write the owner's reply now. Output ONLY the reply text, no quotes, no explanation.")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Local analysis of user-selected chats (aggregate statistics only)
# ---------------------------------------------------------------------------


@dataclass
class AnalysisReport:
    """Aggregated statistics — raw messages are never stored here."""

    message_count: int
    avg_words: float
    avg_chars: float
    emoji_rate: float  # fraction of messages containing >= 1 emoji
    greeting_rate: float
    caps_rate: float  # fraction of first letters capitalised (sentence style)
    exclamation_rate: float
    question_rate: float
    frequent_phrases: List[str] = field(default_factory=list)
    suggested: Optional[StyleProfile] = None

    def to_dict(self) -> Dict:
        return {
            "message_count": self.message_count,
            "avg_words": round(self.avg_words, 2),
            "avg_chars": round(self.avg_chars, 2),
            "emoji_rate": round(self.emoji_rate, 3),
            "greeting_rate": round(self.greeting_rate, 3),
            "caps_rate": round(self.caps_rate, 3),
            "exclamation_rate": round(self.exclamation_rate, 3),
            "question_rate": round(self.question_rate, 3),
            "frequent_phrases": list(self.frequent_phrases),
            "suggested": self.suggested.to_dict() if self.suggested else None,
        }


def _tokenize_words(text: str) -> List[str]:
    return re.findall(r"[0-9A-Za-zА-Яа-яЁё]+(?:['’\-][0-9A-Za-zА-Яа-яЁё]+)*", text.lower())


def _extract_phrases(messages: Sequence[str]) -> List[str]:
    """Frequent short n-grams (2..4 words), stopword-filtered, de-duplicated.

    Only *generic* short phrases are kept (e.g. "спасибо большое",
    "всего доброго"); single words and long spans are excluded so the
    profile never becomes a copy of the owner's messages.
    """
    counter: Counter = Counter()
    for text in messages:
        words = _tokenize_words(text)
        for n in (2, 3, 4):
            for i in range(len(words) - n + 1):
                gram = words[i:i + n]
                if any(w in _STOPWORDS_RU or w in _STOPWORDS_EN for w in gram):
                    continue
                counter[" ".join(gram)] += 1
    ranked = [(phrase, count) for phrase, count in counter.most_common()
              if count >= _MIN_PHRASE_OCCURRENCES]
    # Prefer shorter, more distinctive phrases; drop phrases contained in others.
    ranked.sort(key=lambda item: (len(item[0].split()), -item[1]))
    chosen: List[str] = []
    for phrase, _count in ranked:
        if any(phrase in other or other in phrase for other in chosen):
            continue
        chosen.append(phrase)
        if len(chosen) >= _MAX_PHRASES:
            break
    return chosen


def analyze_messages(outgoing_messages: Sequence[str]) -> AnalysisReport:
    """Compute a style profile from the owner's *own* messages only.

    Caller must filter to outgoing messages and to chats the user selected.
    """
    texts = [m for m in outgoing_messages if m and m.strip()]
    if not texts:
        return AnalysisReport(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, [], None)

    word_counts = [len(_tokenize_words(t)) for t in texts]
    avg_words = sum(word_counts) / len(texts)
    avg_chars = sum(len(t) for t in texts) / len(texts)
    emoji_rate = sum(1 for t in texts if _EMOJI_RE.search(t)) / len(texts)
    greeting_rate = sum(1 for t in texts if _GREETING_RE.match(t)) / len(texts)
    caps_rate = sum(
        1 for t in texts if t[:1].isupper()
    ) / len(texts)
    exclamation_rate = sum(1 for t in texts if "!" in t) / len(texts)
    question_rate = sum(1 for t in texts if "?" in t) / len(texts)
    phrases = _extract_phrases(texts)

    suggested = StyleProfile(
        length="short" if avg_words <= 8 else ("long" if avg_words >= 35 else "medium"),
        emoji_level="none" if emoji_rate < 0.05 else ("often" if emoji_rate >= 0.5 else "rare"),
        formality=2 if caps_rate >= 0.7 else (0 if caps_rate <= 0.2 else 1),
        favorite_phrases=phrases,
    )
    return AnalysisReport(
        message_count=len(texts),
        avg_words=avg_words,
        avg_chars=avg_chars,
        emoji_rate=emoji_rate,
        greeting_rate=greeting_rate,
        caps_rate=caps_rate,
        exclamation_rate=exclamation_rate,
        question_rate=question_rate,
        frequent_phrases=phrases,
        suggested=suggested,
    )


def merge_profiles(base: StyleProfile, suggested: Optional[StyleProfile]) -> StyleProfile:
    """Propose a merged profile from analysis, for user review in the UI.

    The statistics-derived fields (length, emoji level, formality) come from
    the analysis; free-form user data (custom instructions, signature,
    do/don't rules, tone, language) is always preserved, and favourite
    phrases are taken from the analysis only if the user has none yet.
    Callers must let the user confirm before persisting the result.
    """
    if suggested is None:
        return base
    return StyleProfile(
        tone=base.tone,
        length=suggested.length,
        formality=suggested.formality,
        emoji_level=suggested.emoji_level,
        language=base.language,
        favorite_phrases=list(base.favorite_phrases or suggested.favorite_phrases),
        signature=base.signature,
        custom_instructions=base.custom_instructions,
        do_rules=list(base.do_rules),
        dont_rules=list(base.dont_rules),
    )
