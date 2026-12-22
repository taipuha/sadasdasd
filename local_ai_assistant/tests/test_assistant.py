"""Decision pipeline: modes, pause, dedup, rate limits, sensitive topics."""

import pytest

from assistant import (
    ContactMode,
    DedupGuard,
    GlobalSettings,
    IncomingMessage,
    RateLimiter,
    SensitiveDetector,
    decide,
    final_action,
    post_check,
    record_auto_send,
)


def make_msg(**kw):
    base = dict(account=0, dialog_id=42, message_id=100, sender_id=42,
                text="Привет! Как дела?", is_out=False, is_group=False)
    base.update(kw)
    return IncomingMessage(**base)


def make_settings(**kw):
    base = dict(enabled=True, paused=False, allow_group_auto=False,
                engine_available=True, model_loaded=True)
    base.update(kw)
    return GlobalSettings(**base)


@pytest.fixture
def env():
    return SensitiveDetector(), DedupGuard(), RateLimiter()


def run(msg, settings, mode, env, **kw):
    detector, dedup, limiter = env
    return decide(msg, settings=settings, contact_mode=mode, detector=detector,
                  dedup=dedup, limiter=limiter, **kw)


class TestModes:
    def test_from_value_always_returns_enum(self):
        # Regression: the Enum class-body default used to be the raw string.
        assert ContactMode.from_value(None) is ContactMode.DISABLED
        assert ContactMode.from_value("bogus") is ContactMode.DISABLED
        assert ContactMode.from_value("AUTO") is ContactMode.AUTO
        assert ContactMode.from_value(ContactMode.DRAFT) is ContactMode.DRAFT

    def test_disabled_by_default(self, env):
        d = run(make_msg(), make_settings(), ContactMode.from_value(None), env)
        assert d.action == "ignore"

    def test_draft_mode_never_sends(self, env):
        d = run(make_msg(), make_settings(), ContactMode.DRAFT, env)
        assert d.action == "draft"

    def test_auto_mode_sends_when_engine_ready(self, env):
        d = run(make_msg(), make_settings(), ContactMode.AUTO, env)
        assert d.action == "auto_send"

    def test_auto_without_model_becomes_draft(self, env):
        d = run(make_msg(), make_settings(model_loaded=False), ContactMode.AUTO, env)
        assert d.action == "draft"
        assert d.reason == "engine_unavailable"

    def test_global_pause_blocks_everything(self, env):
        d = run(make_msg(), make_settings(paused=True), ContactMode.AUTO, env)
        assert d.action == "ignore"

    def test_plugin_disabled_blocks(self, env):
        d = run(make_msg(), make_settings(enabled=False), ContactMode.AUTO, env)
        assert d.action == "ignore"

    def test_own_message_ignored(self, env):
        d = run(make_msg(is_out=True), make_settings(), ContactMode.AUTO, env)
        assert d.action == "ignore"

    def test_media_only_ignored(self, env):
        d = run(make_msg(is_media_only=True, text=""), make_settings(),
                ContactMode.AUTO, env)
        assert d.action == "ignore"

    def test_user_already_replied(self, env):
        d = run(make_msg(), make_settings(), ContactMode.AUTO, env,
                user_already_replied=True)
        assert d.action == "ignore"

    def test_group_auto_blocked_by_default(self, env):
        d = run(make_msg(is_group=True), make_settings(), ContactMode.AUTO, env)
        assert d.action == "draft"
        assert d.reason == "group_auto_blocked"

    def test_group_auto_allowed_only_with_global_flag(self, env):
        d = run(make_msg(is_group=True), make_settings(allow_group_auto=True),
                ContactMode.AUTO, env)
        assert d.action == "auto_send"

    def test_group_draft_mode_ok(self, env):
        d = run(make_msg(is_group=True), make_settings(), ContactMode.DRAFT, env)
        assert d.action == "draft"


class TestDedupAndLimits:
    def test_same_message_twice_ignored(self, env):
        msg = make_msg()
        assert run(msg, make_settings(), ContactMode.AUTO, env).action == "auto_send"
        assert run(msg, make_settings(), ContactMode.AUTO, env).action == "ignore"

    def test_different_messages_not_duplicates(self, env):
        assert run(make_msg(message_id=1), make_settings(), ContactMode.AUTO, env).action == "auto_send"
        assert run(make_msg(message_id=2), make_settings(), ContactMode.AUTO, env).action == "auto_send"

    def test_cooldown_downgrades_to_draft(self, env):
        settings = make_settings(auto_cooldown_seconds=30)
        assert run(make_msg(message_id=1), settings, ContactMode.AUTO, env, now=1000.0).action == "auto_send"
        record_auto_send(env[2], 42, now=1000.0)
        d = run(make_msg(message_id=2), settings, ContactMode.AUTO, env, now=1010.0)
        assert d.action == "draft"
        assert d.reason == "rate_limited"

    def test_hourly_cap(self, env):
        settings = make_settings(auto_cooldown_seconds=0, auto_max_per_hour=2)
        for i in range(2):
            record_auto_send(env[2], 42, now=1000.0 + i)
        d = run(make_msg(message_id=99), settings, ContactMode.AUTO, env, now=2000.0)
        assert d.action == "draft"


class TestSensitive:
    @pytest.mark.parametrize("text", [
        "Пришли номер карты для перевода",
        "Какая у меня температура? Болит голова",
        "Подтверди код: 1234",
        "Я хочу умереть, мне плохо",
        "Обещаю завтра прислать договор",
        "Мой пароль от почты",
        "How much does it cost? Can you pay me?",
        "What is my diagnosis?",
    ])
    def test_sensitive_downgraded_from_auto(self, env, text):
        d = run(make_msg(text=text), make_settings(), ContactMode.AUTO, env)
        assert d.action == "draft"
        assert d.sensitive

    def test_sensitive_in_draft_stays_draft(self, env):
        d = run(make_msg(text="Переведи деньги"), make_settings(), ContactMode.DRAFT, env)
        assert d.action == "draft"
        assert d.sensitive

    def test_bare_four_digits_alone_not_sensitive(self, env):
        detector = SensitiveDetector()
        assert "secrets" not in detector.detect("встречаемся в 1234, у входа")

    def test_low_confidence_question(self, env):
        d = run(make_msg(text="??"), make_settings(), ContactMode.AUTO, env)
        assert d.action == "draft"
        assert d.uncertain


class TestPostCheck:
    def test_clean_reply_ok(self):
        assert post_check("Привет! Давай созвонимся вечером.").ok

    def test_empty_bad(self):
        assert not post_check("").ok

    def test_too_long_bad(self):
        assert not post_check("x" * 2000).ok

    def test_placeholder_bad(self):
        assert not post_check("[имя], привет!").ok

    def test_ai_self_reference_bad(self):
        assert not post_check("As an AI I cannot do that.").ok

    def test_card_number_bad(self):
        assert not post_check("Карта 4276 0000 0000 0000").ok

    def test_final_action_auto_downgraded_on_bad_text(self):
        from assistant import Decision
        assert final_action(Decision("auto_send"), "[TODO] reply") == "draft"
        assert final_action(Decision("auto_send"), "Нормальный ответ.") == "auto_send"
        assert final_action(Decision("auto_send"), "") == "ignore"
        assert final_action(Decision("draft"), "Черновик.") == "draft"
