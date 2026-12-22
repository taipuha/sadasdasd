"""Core decision logic for the local AI assistant.

This module is deliberately free of Telegram / Android / SDK imports so it
can be unit-tested on a plain host. It answers one question:

    "For this incoming message, should the assistant do nothing, prepare a
    draft, or send an auto-reply?"

Safety invariants enforced here (and only here):

* Auto-reply is opt-in per contact and OFF by default.
* A global pause disables everything, including drafts.
* The same message is never processed twice (dedup guard).
* Rate limits prevent reply loops / bursts.
* Sensitive topics (health, money, legal, secrets, crisis, commitments)
  and low-confidence situations always downgrade auto-reply to a draft.
* Group chats never auto-reply unless explicitly allowed globally *and*
  enabled for that specific chat.
* Outgoing (own) messages are never answered.
"""

from __future__ import annotations

import enum
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Iterable, List, Optional, Sequence, Set

# ---------------------------------------------------------------------------
# Modes and data types
# ---------------------------------------------------------------------------


class ContactMode(enum.Enum):
    """Per-contact AI mode. ``DISABLED`` is the safe default."""

    DISABLED = "disabled"
    DRAFT = "draft"
    AUTO = "auto"

    @classmethod
    def from_value(cls, value: object, default: Optional["ContactMode"] = None) -> "ContactMode":
        # NOTE: do not use ``default=DISABLED`` in the signature — inside an
        # Enum class body the name still refers to the raw string value, so
        # the default would be 'disabled' instead of the enum member.
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            try:
                return cls(value.lower())
            except ValueError:
                pass
        if isinstance(default, cls):
            return default
        return cls.DISABLED


@dataclass(frozen=True)
class IncomingMessage:
    """Normalised view of a Telegram message (no SDK types leak in here)."""

    account: int
    dialog_id: int
    message_id: int
    sender_id: int
    text: str
    is_out: bool = False  # True for messages sent by the account owner
    is_group: bool = False  # group / supergroup / channel
    is_media_only: bool = False
    date: int = 0


@dataclass
class Decision:
    """Outcome of :func:`decide`."""

    action: str  # "ignore" | "draft" | "auto_send"
    reason: str = ""
    sensitive: bool = False
    uncertain: bool = False

    @property
    def should_generate(self) -> bool:
        return self.action in ("draft", "auto_send")


@dataclass
class GlobalSettings:
    """Plugin-wide switches (stored via ``BasePlugin`` settings on device)."""

    enabled: bool = True
    paused: bool = False
    allow_group_auto: bool = False
    context_size: int = 8
    auto_cooldown_seconds: int = 30
    auto_max_per_hour: int = 20
    engine_available: bool = False
    model_loaded: bool = False


# ---------------------------------------------------------------------------
# Sensitive-topic detection
# ---------------------------------------------------------------------------

# Each category maps to (regexes). Matching is case-insensitive and works on
# both Russian and English. This is a heuristic safety net, not a classifier:
# when in doubt it flags the message, and auto-reply is downgraded to a draft.
_SENSITIVE_PATTERNS: Dict[str, List[re.Pattern]] = {}


def _compile(patterns: Dict[str, List[str]]) -> Dict[str, List[re.Pattern]]:
    return {
        name: [re.compile(p, re.IGNORECASE) for p in pats]
        for name, pats in patterns.items()
    }


_SENSITIVE_PATTERNS = _compile(
    {
        "health": [
            r"\b(диагноз|лечение|лекарств\w*|доза|симптом\w*|больн\w*|боль в|"
            r"давлен\w*|температур\w*|аллерг\w*|врач\w*|больниц\w*|здоровь\w*)\b",
            r"\b(diagnos\w*|treatment|medication\w*|dosage|symptom\w*|sick|"
            r"doctor\w*|hospital\w*|pain|fever|prescription|therapy)\b",
        ],
        "money": [
            r"\b(перевод\w*|оплатив\w*|деньги|счёт|реквизит\w*|карточк\w*|"
            r"квитанц\w*|долг\w*|зарплат\w*|кредит\w*|налог\w*|банк\w*|"
            r"цен[ауы]|стоимост\w*|скидк\w*|зарплата)\b",
            r"\b(payment\w*|pay me|transfer\w*|bank\w*|card number|"
            r"invoice|salary|loan|tax\w*|price|refund|wallet)\b",
            r"\b\d{4}\s?\d{4}\s?\d{4}\s?\d{4}\b",  # card-like number
        ],
        "legal": [
            r"\b(договор\w*|юрист\w*|суд\w*|иск\w*|адвокат\w*|позов\w*|"
            r"ответственност\w*|штраф\w*|правонаруш\w*|соглашен\w*|заказ\w*)\b",
            r"\b(lawsuit|attorney|lawyer|legal|court|contract|settlement|"
            r"liabilit\w*|fine|violation)\b",
        ],
        "secrets": [
            r"\b(парол\w*|код\w* \w*|секретн\w*|пин[- ]?код|одноразов\w* код|"
            r"доступ\w* к (аккаунт|почт|парол))\b",
            r"\b(password\w*|pin[- ]?code|secret|one[- ]?time code|otp|"
            r"recovery code|api[- ]?key|seed phrase)\b",
            r"\b\d{4}\b",  # bare 4-digit code (OTP) — only when combined with "code"-ish words below
        ],
        "crisis": [
            r"\b(суицид\w*|не хочу жить|хочу умереть|покончить с собой|"
            r"убийств\w*|насильств\w*|угроз\w*|самоповрежд\w*)\b",
            r"\b(suicid\w*|kill myself|end my life|self[- ]?harm|"
            r"hurt myself|abuse|violence|threaten\w*)\b",
        ],
        "commitment": [
            r"\b(обеща\w*|гарантиру\w*|сделаю к|пришлю (сегодня|завтра|к)|"
            r"договорюсь|подпишу|забронирую|оплачу|встречусь|приеду|"
            r"завтра (пришлю|сделаю|буду|приеду)|к (понедельник|вторник|"
            r"среду|четверг|пятницу|субботу|воскресенье|вечеру|утру))\b",
            r"\b(i promise|i guarantee|i will (send|do|pay|come|sign)|"
            r"book(ed|ing)|reserve|confirm(ed|ing)|deadline)\b",
        ],
        "personal_data": [
            r"\b\d{2}[\s-]\d{3}[\s-]\d{2}[\s-]\d{2}\b",  # RU phone
            r"\+\d[\d\s\-()]{9,}",  # international phone
            r"\b\d{4}\s?\d{6}\s?\d{5}\b",  # passport-like
            r"\b(паспорт\w*|адрес\w* прописк|дата рождения|снилс|инн)\b",
            r"\b(passport|date of birth|social security)\b",
        ],
    }
)

# Bare 4-digit numbers alone are too noisy; only treat as secret when the
# message also mentions a code-like word.
_CODE_WORD = re.compile(
    r"\b(код|code|otp|парол|password|пин|pin|подтвержд\w*|верификац\w*)\b",
    re.IGNORECASE,
)


class SensitiveDetector:
    """Heuristic detector; returns the set of matched categories."""

    def detect(self, text: str) -> Set[str]:
        if not text:
            return set()
        found: Set[str] = set()
        for category, patterns in _SENSITIVE_PATTERNS.items():
            for pattern in patterns:
                if pattern.search(text):
                    if category == "secrets" and pattern.pattern == r"\b\d{4}\b":
                        if not _CODE_WORD.search(text):
                            continue
                    found.add(category)
                    break
        return found

    def is_sensitive(self, text: str) -> bool:
        return bool(self.detect(text))


# ---------------------------------------------------------------------------
# Dedup guard and rate limiter
# ---------------------------------------------------------------------------


class DedupGuard:
    """Remember recently processed messages so one update never replies twice.

    Keys are ``(account, dialog_id, message_id)``. Bounded FIFO storage.
    """

    def __init__(self, max_entries: int = 2000):
        self._seen: "OrderedSet" = _OrderedSet(max_entries)

    def check_and_mark(self, account: int, dialog_id: int, message_id: int) -> bool:
        """Return True if this is a duplicate, otherwise record it."""
        return self._seen.add((account, dialog_id, message_id))


class _OrderedSet:
    """Bounded set with FIFO eviction (dict preserves insertion order)."""

    def __init__(self, max_entries: int):
        self._max = max(1, max_entries)
        self._items: Dict[tuple, None] = {}

    def add(self, key: tuple) -> bool:
        if key in self._items:
            return True
        self._items[key] = None
        while len(self._items) > self._max:
            self._items.pop(next(iter(self._items)))
        return False


class RateLimiter:
    """Throttle auto-replies: per-contact cooldown and hourly cap."""

    def __init__(self):
        self._last_auto: Dict[int, float] = {}
        self._hourly: Dict[int, Deque[float]] = {}

    def allow_auto(self, dialog_id: int, now: float, cooldown: int, max_per_hour: int) -> bool:
        last = self._last_auto.get(dialog_id)
        if last is not None and now - last < max(0, cooldown):
            return False
        window = self._hourly.setdefault(dialog_id, deque())
        cutoff = now - 3600
        while window and window[0] <= cutoff:
            window.popleft()
        if len(window) >= max(1, max_per_hour):
            return False
        return True

    def record_auto(self, dialog_id: int, now: float) -> None:
        self._last_auto[dialog_id] = now
        self._hourly.setdefault(dialog_id, deque()).append(now)


# ---------------------------------------------------------------------------
# Decision pipeline
# ---------------------------------------------------------------------------


def _is_low_confidence(text: str) -> bool:
    """True when the message is too vague to answer safely on its own."""
    stripped = text.strip()
    if not stripped:
        return True
    if len(stripped) <= 2:  # "??", "ок", single emoji, …
        return True
    # Pure punctuation / emoji-only messages carry no actionable content.
    if not any(ch.isalnum() for ch in stripped):
        return True
    return False


def decide(
    msg: IncomingMessage,
    *,
    settings: GlobalSettings,
    contact_mode: ContactMode,
    detector: SensitiveDetector,
    dedup: DedupGuard,
    limiter: RateLimiter,
    user_already_replied: bool = False,
    now: Optional[float] = None,
) -> Decision:
    """Decide what to do with one incoming message. Pure — no I/O."""
    if now is None:
        now = time.time()

    # 1. Never answer ourselves, service messages, or non-text content.
    if msg.is_out:
        return Decision("ignore", "own_message")
    if msg.is_media_only or not msg.text.strip():
        return Decision("ignore", "no_text")
    if not settings.enabled:
        return Decision("ignore", "plugin_disabled")
    if settings.paused:
        return Decision("ignore", "global_pause")

    # 2. Deduplicate before doing any expensive work.
    if dedup.check_and_mark(msg.account, msg.dialog_id, msg.message_id):
        return Decision("ignore", "duplicate")

    # 3. The user already answered manually — do not pile on.
    if user_already_replied:
        return Decision("ignore", "user_already_replied")

    # 4. Per-contact mode. DISABLED is the default for unknown contacts.
    if contact_mode is ContactMode.DISABLED:
        return Decision("ignore", "mode_disabled")

    # 5. Groups: never auto unless explicitly allowed globally AND the chat
    #    was explicitly set to AUTO.
    if msg.is_group and contact_mode is ContactMode.AUTO and not settings.allow_group_auto:
        return Decision("draft", "group_auto_blocked", uncertain=True)

    # 6. Sensitive topics and low-confidence messages never auto-send.
    sensitive = detector.detect(msg.text)
    uncertain = _is_low_confidence(msg.text)
    if sensitive or uncertain:
        reason = "sensitive:" + ",".join(sorted(sensitive)) if sensitive else "low_confidence"
        return Decision(
            "draft",
            reason,
            sensitive=bool(sensitive),
            uncertain=uncertain,
        )

    # 7. Draft mode always produces a draft.
    if contact_mode is ContactMode.DRAFT:
        return Decision("draft", "mode_draft")

    # 8. Auto mode needs a working local engine and rate-limit approval.
    if not (settings.engine_available and settings.model_loaded):
        return Decision("draft", "engine_unavailable", uncertain=True)
    if not limiter.allow_auto(
        msg.dialog_id,
        now=now,
        cooldown=settings.auto_cooldown_seconds,
        max_per_hour=settings.auto_max_per_hour,
    ):
        return Decision("draft", "rate_limited", uncertain=True)

    return Decision("auto_send", "ok")


def record_auto_send(limiter: RateLimiter, dialog_id: int, now: Optional[float] = None) -> None:
    limiter.record_auto(dialog_id, now if now is not None else time.time())


# ---------------------------------------------------------------------------
# Post-generation safety checks
# ---------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"\[.*?\]\s*\(?[^)]*\)?|\bTODO\b|\bLorem ipsum\b", re.IGNORECASE)
_AI_SELF_REF = re.compile(
    r"as an (ai|language model)|я (искусственн\w* (интеллект|модель)|ии|бот)",
    re.IGNORECASE,
)
_URL = re.compile(r"https?://|www\.", re.IGNORECASE)
_CARD_LIKE = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\s?\d{4}\b")


@dataclass
class PostCheckResult:
    ok: bool
    reasons: List[str] = field(default_factory=list)


def post_check(text: str, *, max_length: int = 1200) -> PostCheckResult:
    """Validate a generated reply before it may be auto-sent.

    Any failure downgrades the decision to a draft (or drops it if the text
    is unusable). The user must never see a hallucinated promise sent alone.
    """
    reasons: List[str] = []
    if not text or not text.strip():
        reasons.append("empty")
    if len(text) > max_length:
        reasons.append("too_long")
    if _PLACEHOLDER.search(text):
        reasons.append("placeholder")
    if _AI_SELF_REF.search(text):
        reasons.append("ai_self_reference")
    if _CARD_LIKE.search(text):
        reasons.append("card_like_number")
    return PostCheckResult(ok=not reasons, reasons=reasons)


def final_action(
    decision: Decision,
    generated: str,
    *,
    max_length: int = 1200,
) -> str:
    """Map a generation result to ``auto_send`` / ``draft`` / ``ignore``.

    Auto-send survives only if the original decision was auto_send *and*
    the text passes every post-check. Everything else becomes a draft for
    human review; unusable text is ignored entirely.
    """
    if decision.action == "ignore":
        return "ignore"
    check = post_check(generated, max_length=max_length)
    if not check.ok and "empty" in check.reasons:
        return "ignore"
    if decision.action == "auto_send" and not check.ok:
        return "draft"
    return decision.action
