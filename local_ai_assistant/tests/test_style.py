"""Style profile: prompt building and aggregate-only local analysis."""

import pytest

from style import (
    StyleProfile,
    analyze_messages,
    build_system_prompt,
    build_user_prompt,
    merge_profiles,
)


def test_profile_roundtrip():
    p = StyleProfile(tone="formal", formality=2, favorite_phrases=["хорошего дня"])
    assert StyleProfile.from_dict(p.to_dict()).favorite_phrases == ["хорошего дня"]
    assert StyleProfile.from_dict({}).formality == 1


def test_prompt_contains_style_and_safety_rules():
    p = StyleProfile(tone="friendly", emoji_level="none", favorite_phrases=["ок"])
    prompt = build_system_prompt(p)
    assert "Do NOT invent facts" in prompt
    assert "Do not use emojis" in prompt
    assert '"ок"' in prompt
    assert "same language as the last incoming message" in prompt


def test_prompt_contact_override():
    p = StyleProfile()
    prompt = build_system_prompt(p, contact_override={"custom_instructions": "пиши короче"})
    assert "пиши короче" in prompt


def test_user_prompt_labels_history():
    text = build_user_prompt("SYS", [("owner", "привет"), ("contact", "привет!")], "как дела?")
    assert "Owner: привет" in text
    assert "Contact (last message): \"как дела?\"" in text
    assert "Output ONLY the reply text" in text


def test_analysis_is_aggregate_only():
    msgs = [
        "Привет! Как дела? 😊",
        "ок, спасибо большое за помощь",
        "спасибо большое, всё супер",
        "Хорошо, давай завтра созвонимся",
        "Привет! Всё отлично у тебя?",
        "спасибо большое, уже получил",
    ]
    report = analyze_messages(msgs)
    assert report.message_count == 6
    assert report.emoji_rate == pytest.approx(1 / 6)
    assert report.question_rate > 0
    # Suggested profile is derived, raw messages are not stored anywhere.
    assert report.suggested is not None
    assert "спасибо большое" in report.suggested.favorite_phrases
    assert "Привет!" not in str(report.to_dict())


def test_analysis_empty():
    report = analyze_messages([])
    assert report.message_count == 0
    assert report.suggested is None


def test_merge_keeps_user_text():
    base = StyleProfile(custom_instructions="моё описание", signature="— Аня",
                        favorite_phrases=["свой стиль"])
    suggested = StyleProfile(length="short", emoji_level="often", formality=0)
    merged = merge_profiles(base, suggested)
    assert merged.custom_instructions == "моё описание"
    assert merged.signature == "— Аня"
    assert merged.favorite_phrases == ["свой стиль"]
    assert merged.length == "short"
    assert merged.emoji_level == "often"
