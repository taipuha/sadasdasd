"""Local AI Assistant — exteraGram plugin (entry point).

The account owner describes their communication style (questionnaire or a
local analysis of chats they explicitly select). A small GGUF model runs
entirely on-device through ``libllama.so`` (ctypes, see ``llama_engine.py``).
Per contact the owner picks: disabled / drafts / auto-reply. Auto-reply is
off by default, never answers sensitive or low-confidence messages, and
never initiates new conversations.

Only documented SDK APIs are used: ``BasePlugin`` lifecycle and update
hooks, ``ui.settings`` controls, ``client_utils.send_text`` /
``send_request`` / ``run_on_queue``, ``file_utils`` storage helpers and
``ui.bulletin`` notifications. Message content is never written to logs.
"""

import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional

# Sibling modules are resolved by the Elyx importer itself (its isolated
# namespace, see docs/elyx/modules-and-imports), so no sys.path surgery is
# needed. The guarded fallback below only helps plain-Python loading; the
# Elyx importer execs modules WITHOUT defining __file__, so never touch it
# unguarded (that caused NameError on install).
if "__file__" in globals():
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    except Exception:
        pass

from base_plugin import BasePlugin, HookResult, MenuItemData, MenuItemType
from ui.settings import (
    Custom,
    Divider,
    EditText,
    Header,
    Input,
    Selector,
    SimpleSettingFactory,
    Switch,
    Text,
)
from client_utils import PLUGINS_QUEUE, run_on_queue, send_request, send_text
from file_utils import delete_file, ensure_dir_exists, get_plugins_dir
from ui.bulletin import BulletinHelper

# Android widgets for the download progress bar. Guarded so a future app
# build that renames a class degrades to text-only progress instead of
# failing to load the whole plugin.
try:
    from android.view import Gravity
    from android.widget import LinearLayout, ProgressBar, TextView
    from org.telegram.messenger import AndroidUtilities
    from org.telegram.ui.Components import LayoutHelper
    from android_utils import run_on_ui_thread

    _HAS_PROGRESS_UI = True
except Exception:  # pragma: no cover - device only
    Gravity = LinearLayout = ProgressBar = TextView = None
    AndroidUtilities = LayoutHelper = None
    run_on_ui_thread = None
    _HAS_PROGRESS_UI = False

# Sibling modules: the Elyx importer loads this file as a package submodule
# (ElyxPlugins.<id>.plugin.src.main), where plain `from assistant import ...`
# fails with ModuleNotFoundError — relative imports are required there.
# The flat fallback covers plain-Python loading (dev-server, tests).
try:
    from .assistant import (
        ContactMode,
        DedupGuard,
        Decision,
        GlobalSettings,
        IncomingMessage,
        RateLimiter,
        SensitiveDetector,
        decide,
        final_action,
        record_auto_send,
    )
    from .history import (
        HistoryMessage,
        LocalChatCache,
        build_input_peer,
        fetch_history,
        parse_history_response,
        peer_to_dialog_id,
    )
    from .llama_engine import LLAMA_CPP_TAG, EngineUnavailable, GenerationError, LlamaEngine
    from .model_catalog import (
        CATALOG,
        CATALOG_BY_ID,
        ModelInfo,
        ModelManager,
        detect_device,
        download_file,
        resolve_effective_model_id,
        verify_file,
    )
    from .native_lib import (
        delete_native_lib,
        download_native_lib,
        has_engine,
        supports_download,
    )
    from .storage import JsonStore
    from .style import (
        AnalysisReport,
        StyleProfile,
        analyze_messages,
        build_system_prompt,
        build_user_prompt,
        merge_profiles,
    )
except ImportError:  # pragma: no cover - non-Elyx loading path
    from assistant import (
        ContactMode,
        DedupGuard,
        Decision,
        GlobalSettings,
        IncomingMessage,
        RateLimiter,
        SensitiveDetector,
        decide,
        final_action,
        record_auto_send,
    )
    from history import (
        HistoryMessage,
        LocalChatCache,
        build_input_peer,
        fetch_history,
        parse_history_response,
        peer_to_dialog_id,
    )
    from llama_engine import LLAMA_CPP_TAG, EngineUnavailable, GenerationError, LlamaEngine
    from model_catalog import (
        CATALOG,
        CATALOG_BY_ID,
        ModelInfo,
        ModelManager,
        detect_device,
        download_file,
        resolve_effective_model_id,
        verify_file,
    )
    from native_lib import (
        delete_native_lib,
        download_native_lib,
        has_engine,
        supports_download,
    )
    from storage import JsonStore
    from style import (
        AnalysisReport,
        StyleProfile,
        analyze_messages,
        build_system_prompt,
        build_user_prompt,
        merge_profiles,
    )

# Telegram Java classes are imported lazily inside helper methods so the
# module stays importable (and the plugin degrades gracefully) if a future
# app build renames them. History fetch is then simply unavailable.
try:  # pragma: no cover - device only
    from org.telegram.tgnet import TLRPC  # type: ignore
    from org.telegram.messenger import ContactsController, UserConfig  # type: ignore
except Exception:  # pragma: no cover
    TLRPC = None  # type: ignore
    ContactsController = None  # type: ignore
    UserConfig = None  # type: ignore

_CONTEXT_OPTIONS = [4, 8, 12, 20]
_COOLDOWN_OPTIONS = [10, 30, 60, 120]
_HOURLY_OPTIONS = [5, 10, 20, 50]
_MODE_ITEMS = ["Выключено", "Предлагать черновики", "Отвечать автоматически"]
_MODE_BY_INDEX = [ContactMode.DISABLED, ContactMode.DRAFT, ContactMode.AUTO]
_INDEX_BY_MODE = {mode: i for i, mode in enumerate(_MODE_BY_INDEX)}
_TONES = ["friendly", "neutral", "formal", "playful", "laconic"]
_LENGTHS = ["short", "medium", "long"]
_EMOJI_LEVELS = ["none", "rare", "often"]
_LANGUAGES = ["auto", "ru", "en", "any"]


class LocalAiAssistantPlugin(BasePlugin):
    """Local AI assistant: drafts and (per-contact opt-in) auto-replies."""

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def on_plugin_load(self):
        self._detector = SensitiveDetector()
        self._dedup = DedupGuard()
        self._limiter = RateLimiter()
        self._cache = LocalChatCache()
        self._engine: Optional[LlamaEngine] = None
        self._loaded_model_id: Optional[str] = None
        self._engine_lock = threading.RLock()
        self._download_cancel = threading.Event()
        # Live download progress, shared between worker threads and the
        # progress-bar row on the UI thread.
        self._download_progress = {"active": False, "done": 0, "total": 0, "label": ""}
        self._progress_views: list = []
        self._init_stores()

        # Incoming messages arrive as TL_updateNewMessage updates.
        self.add_hook("TL_updateNewMessage")

        self.add_menu_item(
            MenuItemData(
                menu_type=MenuItemType.PROFILE_ACTION_MENU,
                text="Настроить ИИ для контакта",
                on_click=self._menu_contact_settings,
                subtext="Режим: выключено / черновики / автоответ",
                priority=10,
            )
        )
        self.add_menu_item(
            MenuItemData(
                menu_type=MenuItemType.CHAT_ACTION_MENU,
                text="Проанализировать чат для стиля",
                on_click=self._menu_analyze_chat,
                subtext="Локальный анализ только этого чата",
                priority=10,
            )
        )
        self.add_menu_item(
            MenuItemData(
                menu_type=MenuItemType.CHAT_ACTION_MENU,
                text="ИИ: режим этого чата",
                on_click=self._menu_chat_settings,
                subtext="Включить / выключить ИИ для чата",
                priority=9,
            )
        )

    def on_plugin_unload(self):
        if self._engine is not None:
            try:
                self._engine.unload()
            except Exception:
                pass
            self._loaded_model_id = None
            self._engine = None
        self._download_cancel.set()

    def _init_stores(self):
        try:
            base = os.path.join(get_plugins_dir(), "local_ai_assistant")
            ensure_dir_exists(base)
            self._base_dir = base
            self._contacts_store = JsonStore(os.path.join(base, "contacts.json"), {})
            self._style_store = JsonStore(os.path.join(base, "style.json"), {})
            self._drafts_store = JsonStore(os.path.join(base, "drafts.json"), [])
            self._analysis_store = JsonStore(os.path.join(base, "analysis.json"), {})
            self._model_manager = ModelManager(os.path.join(base, "models"))
            self._model_manager.selected_model_id = self.get_setting("selected_model_id", None)
        except Exception:
            self.logger.exception("Failed to initialise local storage")
            self._base_dir = None
            self._contacts_store = None
            self._style_store = None
            self._drafts_store = None
            self._analysis_store = None
            self._model_manager = None

    # ------------------------------------------------------------------
    # Update hook: incoming messages
    # ------------------------------------------------------------------

    def on_update_hook(self, update_name: str, account: int, update: Any) -> HookResult:
        result = HookResult()
        if update_name != "TL_updateNewMessage":
            return result
        try:
            message = getattr(update, "message", None)
            if message is None:
                return result
            incoming = self._normalise_message(account, message)
            if incoming is None:
                return result
            # Cache every text message (context + "already replied" checks).
            self._cache.add(HistoryMessage(
                dialog_id=incoming.dialog_id,
                message_id=incoming.message_id,
                sender_id=incoming.sender_id,
                text=incoming.text,
                is_out=incoming.is_out,
                date=incoming.date,
            ))
            run_on_queue(
                lambda: self._handle_incoming(account, incoming), PLUGINS_QUEUE
            )
        except Exception:
            # Never break the client because of the assistant.
            self.logger.exception("Failed to handle TL_updateNewMessage")
        return result

    def _normalise_message(self, account: int, message: Any) -> Optional[IncomingMessage]:
        text = getattr(message, "message", None)
        if not isinstance(text, str):
            return None
        peer = getattr(message, "from_id", None)
        dialog_id = peer_to_dialog_id(peer)
        if dialog_id is None:
            return None
        sender_id = dialog_id
        cls_name = type(peer).__name__ if peer is not None else ""
        is_group = cls_name in ("TL_peerChat", "TL_peerChannel")
        return IncomingMessage(
            account=account,
            dialog_id=dialog_id,
            message_id=int(getattr(message, "id", 0) or 0),
            sender_id=sender_id,
            text=text,
            is_out=bool(getattr(message, "out", False)),
            is_group=is_group,
            is_media_only=getattr(message, "media", None) is not None,
            date=int(getattr(message, "date", 0) or 0),
        )

    # ------------------------------------------------------------------
    # Decision → generation → draft / send
    # ------------------------------------------------------------------

    def _global_settings(self) -> GlobalSettings:
        engine = self._engine
        return GlobalSettings(
            enabled=bool(self.get_setting("enabled", True)),
            paused=bool(self.get_setting("paused", False)),
            allow_group_auto=bool(self.get_setting("allow_group_auto", False)),
            context_size=_CONTEXT_OPTIONS[int(self.get_setting("context_size_idx", 1)) % len(_CONTEXT_OPTIONS)],
            auto_cooldown_seconds=_COOLDOWN_OPTIONS[int(self.get_setting("cooldown_idx", 1)) % len(_COOLDOWN_OPTIONS)],
            auto_max_per_hour=_HOURLY_OPTIONS[int(self.get_setting("hourly_idx", 2)) % len(_HOURLY_OPTIONS)],
            engine_available=engine is not None and engine.is_loaded,
            model_loaded=engine is not None and engine.is_loaded,
        )

    def _contact_mode(self, dialog_id: int) -> ContactMode:
        if self._contacts_store is None:
            return ContactMode.DISABLED
        entry = self._contacts_store.get(str(dialog_id), None)
        if isinstance(entry, dict):
            return ContactMode.from_value(entry.get("mode"))
        return ContactMode.DISABLED

    def _handle_incoming(self, account: int, incoming: IncomingMessage) -> None:
        try:
            settings = self._global_settings()
            already_replied = self._cache.user_already_replied(
                incoming.dialog_id, incoming.message_id)
            decision = decide(
                incoming,
                settings=settings,
                contact_mode=self._contact_mode(incoming.dialog_id),
                detector=self._detector,
                dedup=self._dedup,
                limiter=self._limiter,
                user_already_replied=already_replied,
            )
            if not decision.should_generate:
                return
            context = self._cache.recent(incoming.dialog_id, settings.context_size)
            if len(context) < 2 and TLRPC is not None:
                # Not enough local context yet: try a short history fetch.
                self._fetch_then_generate(account, incoming, decision)
                return
            self._generate_and_act(account, incoming, decision, context)
        except Exception:
            self.logger.exception("Assistant failed for incoming message")

    def _effective_model(self, dialog_id: int) -> Optional[ModelInfo]:
        """Per-contact model if installed, else the global selection."""
        if self._model_manager is None:
            return None
        contact_model_id = None
        if self._contacts_store is not None:
            entry = self._contacts_store.get(str(dialog_id), None)
            if isinstance(entry, dict):
                contact_model_id = entry.get("model_id")
        model_id = resolve_effective_model_id(
            contact_model_id,
            self._model_manager.selected_model_id,
            {m.id for m in self._model_manager.installed()},
        )
        return CATALOG_BY_ID.get(model_id) if model_id else None

    def _generate_and_act(
        self,
        account: int,
        incoming: IncomingMessage,
        decision: Decision,
        context: List[HistoryMessage],
    ) -> None:
        model = self._effective_model(incoming.dialog_id)
        if model is None:
            # No model selected/installed: never send automatically.
            if decision.action == "auto_send":
                self._save_draft(incoming, "", "engine_unavailable")
                BulletinHelper.show_info(
                    "ИИ: модель не выбрана — сообщение сохранено как черновик.")
            return
        try:
            with self._engine_lock:
                self._ensure_engine_loaded(model)
                prompt = self._build_prompt(incoming, context)
                generated = self._engine.generate(prompt, max_tokens=200)
        except Exception:
            self.logger.exception("Local generation failed")
            return
        action = final_action(decision, generated, max_length=1200)
        if action == "ignore":
            return
        text = self._apply_transparency_suffix(generated)
        if action == "auto_send":
            record_auto_send(self._limiter, incoming.dialog_id)
            send_text(incoming.dialog_id, text, replyToMsg=incoming.message_id)
            return
        self._save_draft(incoming, text, decision.reason)
        BulletinHelper.show_info(
            f"ИИ: готов черновик для чата {incoming.dialog_id}. "
            "Откройте настройки плагина, чтобы проверить его.")

    def _build_prompt(self, incoming: IncomingMessage, context: List[HistoryMessage]) -> str:
        profile = self._current_profile()
        override = None
        if self._contacts_store is not None:
            entry = self._contacts_store.get(str(incoming.dialog_id), None)
            if isinstance(entry, dict) and entry.get("custom_instructions"):
                override = {"custom_instructions": entry["custom_instructions"],
                            "tone": entry.get("tone", "")}
        system = build_system_prompt(
            profile,
            contact_override=override,
            context_size=self._global_settings().context_size,
            language_hint=self.get_setting("style_language", "auto"),
        )
        history = []
        for item in context:
            if item.message_id == incoming.message_id:
                continue
            history.append(("owner" if item.is_out else "contact", item.text))
        return build_user_prompt(system, history, incoming.text)

    def _apply_transparency_suffix(self, text: str) -> str:
        if bool(self.get_setting("notify_contact", False)):
            return text + "\n— отправлено с помощью ИИ-ассистента"
        return text

    # ------------------------------------------------------------------
    # Drafts
    # ------------------------------------------------------------------

    def _save_draft(self, incoming: IncomingMessage, text: str, reason: str) -> None:
        if self._drafts_store is None:
            return
        drafts = self._drafts_store.data()
        if not isinstance(drafts, list):
            drafts = []
        drafts.append({
            "id": f"{incoming.account}_{incoming.dialog_id}_{incoming.message_id}",
            "account": incoming.account,
            "dialog_id": incoming.dialog_id,
            "message_id": incoming.message_id,
            "text": text,
            "reason": reason,
            "created": int(time.time()),
        })
        self._drafts_store.save(drafts)

    def _find_draft(self, draft_id: str) -> Optional[Dict]:
        if self._drafts_store is None:
            return None
        drafts = self._drafts_store.data()
        if isinstance(drafts, list):
            for item in drafts:
                if isinstance(item, dict) and item.get("id") == draft_id:
                    return item
        return None

    def _remove_draft(self, draft_id: str) -> None:
        if self._drafts_store is None:
            return
        drafts = self._drafts_store.data()
        if isinstance(drafts, list):
            self._drafts_store.save([d for d in drafts if not (isinstance(d, dict) and d.get("id") == draft_id)])

    def _drafts_page(self) -> List[Any]:
        items: List[Any] = [Header(text="Черновики")]
        if self._drafts_store is None:
            return items + [Text(text="Хранилище недоступно")]
        drafts = self._drafts_store.data()
        if not isinstance(drafts, list) or not drafts:
            return items + [Text(text="Черновиков пока нет")]
        items.append(Text(text=f"Всего черновиков: {len(drafts)}"))
        for draft in reversed(drafts):
            if not isinstance(draft, dict):
                continue
            draft_id = str(draft.get("id", ""))
            preview = (draft.get("text") or "— без текста —")[:80]
            items.append(Text(
                text=f"Чат {draft.get('dialog_id')} · {preview}",
                subtext=f"Причина: {draft.get('reason', '')}",
                create_sub_fragment=self._draft_page_factory(draft_id),
            ))
        return items

    def _draft_page_factory(self, draft_id: str):
        def _create() -> List[Any]:
            draft = self._find_draft(draft_id)
            if draft is None:
                return [Header(text="Черновик"), Text(text="Черновик не найден")]
            return [
                Header(text=f"Черновик для чата {draft.get('dialog_id')}"),
                Text(text=f"Ответ на сообщение №{draft.get('message_id')}"),
                Text(text=f"Причина: {draft.get('reason', '')}"),
                EditText(
                    key=f"draft_text_{draft_id}",
                    hint="Текст черновика (можно редактировать)",
                    default=draft.get("text", ""),
                    multiline=True,
                    max_length=4000,
                    on_change=lambda value: self._on_draft_edit(draft_id, value),
                ),
                Text(text="Отправить черновик", icon="msg_arrow_forward",
                     on_click=lambda _ctx: self._send_draft(draft_id)),
                Text(text="Отклонить черновик", icon="msg_error", red=True,
                     on_click=lambda _ctx: self._discard_draft(draft_id)),
            ]
        return _create

    def _on_draft_edit(self, draft_id: str, value: str) -> None:
        draft = self._find_draft(draft_id)
        if draft is not None:
            draft["text"] = value
            self._drafts_store.save(self._drafts_store.data())

    def _send_draft(self, draft_id: str) -> None:
        draft = self._find_draft(draft_id)
        if draft is None:
            return
        text = self.get_setting(f"draft_text_{draft_id}", draft.get("text", ""))
        if not text or not text.strip():
            BulletinHelper.show_info("Черновик пустой — ничего не отправлено.")
            return
        try:
            send_text(int(draft["dialog_id"]), text, replyToMsg=int(draft["message_id"]))
            self._remove_draft(draft_id)
            BulletinHelper.show_info("Черновик отправлен.")
        except Exception:
            self.logger.exception("Failed to send draft")
            BulletinHelper.show_info("Не удалось отправить черновик.")

    def _discard_draft(self, draft_id: str) -> None:
        self._remove_draft(draft_id)
        BulletinHelper.show_info("Черновик отклонён.")

    # ------------------------------------------------------------------
    # Menu entry points
    # ------------------------------------------------------------------

    def _menu_contact_settings(self, context: Dict[str, Any]) -> None:
        user_id = context.get("userId") or context.get("user_id")
        user = context.get("user")
        if user_id is None and user is not None:
            user_id = getattr(user, "id", None)
        if not user_id:
            BulletinHelper.show_info("Не удалось определить контакт.")
            return
        dialog_id = int(user_id)
        if self._contacts_store is not None and self._contacts_store.get(str(dialog_id)) is None:
            self._contacts_store.set(str(dialog_id), {"mode": ContactMode.DISABLED.value})
        BulletinHelper.show_info(
            f"Контакт {dialog_id}: режим «{self._contact_mode(dialog_id).value}». "
            "Изменить режим можно в настройках плагина → Контакты.")

    def _menu_chat_settings(self, context: Dict[str, Any]) -> None:
        dialog_id = context.get("dialog_id")
        if not dialog_id:
            BulletinHelper.show_info("Не удалось определить чат.")
            return
        dialog_id = int(dialog_id)
        if self._contacts_store is not None and self._contacts_store.get(str(dialog_id)) is None:
            self._contacts_store.set(str(dialog_id), {"mode": ContactMode.DISABLED.value})
        BulletinHelper.show_info(
            f"Чат {dialog_id}: режим «{self._contact_mode(dialog_id).value}». "
            "Изменить режим можно в настройках плагина → Контакты.")

    def _menu_analyze_chat(self, context: Dict[str, Any]) -> None:
        dialog_id = context.get("dialog_id")
        if not dialog_id:
            BulletinHelper.show_info("Не удалось определить чат.")
            return
        dialog_id = int(dialog_id)
        run_on_queue(lambda: self._analyze_chat(dialog_id, context), PLUGINS_QUEUE)

    def _analyze_chat(self, dialog_id: int, context: Dict[str, Any]) -> None:
        if TLRPC is None:
            BulletinHelper.show_info("Анализ недоступен: SDK-классы не загружены.")
            return
        input_peer = self._resolve_input_peer(dialog_id, context)
        if input_peer is None:
            BulletinHelper.show_info("Не удалось получить доступ к истории чата.")
            return
        my_id = self._my_user_id()
        if not my_id:
            BulletinHelper.show_info("Не удалось определить текущего пользователя.")
            return
        fetch_history(
            send_request_fn=send_request,
            tl_rpc=TLRPC,
            input_peer=input_peer,
            dialog_id=dialog_id,
            my_user_id=my_id,
            limit=200,
            on_result=lambda messages: self._on_analysis_history(dialog_id, messages),
        )

    def _on_analysis_history(self, dialog_id: int, messages: List[HistoryMessage]) -> None:
        outgoing = [m.text for m in messages if m.is_out and m.text]
        if len(outgoing) < 5:
            BulletinHelper.show_info(
                f"В чате найдено всего {len(outgoing)} ваших сообщений — "
                "для анализа нужно больше.")
            return
        report = analyze_messages(outgoing)
        if self._analysis_store is not None:
            self._analysis_store.set(str(dialog_id), report.to_dict())
        BulletinHelper.show_info(
            f"Анализ чата {dialog_id} завершён: {report.message_count} сообщений. "
            "Предложенный стиль — в настройках плагина → Стиль.")

    def _resolve_input_peer(self, dialog_id: int, context: Dict[str, Any]) -> Any:
        if TLRPC is None or ContactsController is None:
            return None
        try:
            if dialog_id > 0:  # user
                user = ContactsController.getInstance(0).getUser(dialog_id)
                if user is not None and getattr(user, "access_hash", 0):
                    return build_input_peer(TLRPC, user_id=dialog_id,
                                            access_hash=int(user.access_hash))
            elif dialog_id < -(10 ** 12):  # channel
                channel = ContactsController.getInstance(0).getChannel(-(dialog_id + 10 ** 12))
                if channel is not None and getattr(channel, "access_hash", 0):
                    return build_input_peer(TLRPC, channel_id=-(dialog_id + 10 ** 12),
                                            access_hash=int(channel.access_hash))
            else:  # chat
                return build_input_peer(TLRPC, chat_id=-dialog_id)
        except Exception:
            self.logger.exception("Failed to resolve input peer")
        return None

    def _my_user_id(self) -> Optional[int]:
        if UserConfig is None:
            return None
        try:
            user = UserConfig.getInstance(0).getCurrentUser()
            if user is not None:
                return int(user.id)
        except Exception:
            self.logger.exception("Failed to get current user")
        return None

    def _fetch_then_generate(self, account: int, incoming: IncomingMessage, decision: Decision) -> None:
        if TLRPC is None:
            self._generate_and_act(account, incoming, decision, [])
            return
        input_peer = self._resolve_input_peer(incoming.dialog_id, {})
        my_id = self._my_user_id()
        if input_peer is None or not my_id:
            self._generate_and_act(account, incoming, decision, [])
            return
        fetch_history(
            send_request_fn=send_request,
            tl_rpc=TLRPC,
            input_peer=input_peer,
            dialog_id=incoming.dialog_id,
            my_user_id=my_id,
            limit=self._global_settings().context_size,
            on_result=lambda messages: self._generate_and_act(
                account, incoming, decision, messages),
        )

    # ------------------------------------------------------------------
    # Style
    # ------------------------------------------------------------------

    def _current_profile(self) -> StyleProfile:
        data = {}
        if self._style_store is not None:
            data = self._style_store.data() or {}
        return StyleProfile.from_dict(data)

    def _save_profile(self, profile: StyleProfile) -> None:
        if self._style_store is not None:
            self._style_store.save(profile.to_dict())

    def _style_page(self) -> List[Any]:
        profile = self._current_profile()
        items: List[Any] = [
            Header(text="Стиль общения"),
            Text(text="Анкета задаёт тон, длину, формальность, эмодзи и любимые выражения. "
                      "ИИ не копирует ваши сообщения дословно."),
            Selector(
                key="style_tone", text="Тон",
                items=_TONES,
                default=_TONES.index(profile.tone) if profile.tone in _TONES else 0,
                on_change=lambda idx: self._on_profile_field("tone", _TONES[idx]),
            ),
            Selector(
                key="style_length", text="Длина сообщений",
                items=_LENGTHS,
                default=_LENGTHS.index(profile.length) if profile.length in _LENGTHS else 1,
                on_change=lambda idx: self._on_profile_field("length", _LENGTHS[idx]),
            ),
            Selector(
                key="style_formality", text="Формальность",
                items=["неформально", "нейтрально", "официально"],
                default=profile.formality,
                on_change=lambda idx: self._on_profile_field("formality", idx),
            ),
            Selector(
                key="style_emoji", text="Эмодзи",
                items=_EMOJI_LEVELS,
                default=_EMOJI_LEVELS.index(profile.emoji_level)
                if profile.emoji_level in _EMOJI_LEVELS else 1,
                on_change=lambda idx: self._on_profile_field("emoji_level", _EMOJI_LEVELS[idx]),
            ),
            Selector(
                key="style_language", text="Язык ответов",
                items=_LANGUAGES,
                default=_LANGUAGES.index(profile.language)
                if profile.language in _LANGUAGES else 0,
                on_change=lambda idx: self._on_profile_field("language", _LANGUAGES[idx]),
            ),
            Input(
                key="style_phrases", text="Любимые выражения (через запятую)",
                default=", ".join(profile.favorite_phrases),
                on_change=lambda value: self._on_profile_field(
                    "favorite_phrases", [p.strip() for p in value.split(",") if p.strip()]),
            ),
            Input(
                key="style_signature", text="Подпись / концовка",
                default=profile.signature,
                on_change=lambda value: self._on_profile_field("signature", value),
            ),
            EditText(
                key="style_instructions", hint="Подробное описание вашего стиля…",
                default=profile.custom_instructions, multiline=True, max_length=4000,
                on_change=lambda value: self._on_profile_field("custom_instructions", value),
            ),
            Divider(text="Анализ выбранных чатов"),
            Text(text="Анализ выполняется локально, только для чатов, которые вы "
                      "выберете через меню чата: «Проанализировать чат для стиля»."),
        ]
        if self._analysis_store is not None:
            reports = self._analysis_store.data()
            if isinstance(reports, dict) and reports:
                for dialog_id, report in list(reports.items())[-3:]:
                    if not isinstance(report, dict):
                        continue
                    items.append(Text(
                        text=f"Чат {dialog_id}: {report.get('message_count', 0)} сообщений, "
                             f"~{report.get('avg_words', 0)} слов, "
                             f"эмодзи {round(100 * report.get('emoji_rate', 0))}%",
                        subtext="Предложение стиля можно применить ниже",
                    ))
                items.append(Text(
                    text="Применить предложенный стиль (сохранит тон/длину/эмодзи из анализа)",
                    on_click=lambda _ctx: self._apply_analysis_suggestion(),
                ))
        return items

    def _on_profile_field(self, field_name: str, value: Any) -> None:
        profile = self._current_profile()
        setattr(profile, field_name, value)
        self._save_profile(profile)

    def _apply_analysis_suggestion(self) -> None:
        if self._analysis_store is None:
            return
        reports = self._analysis_store.data()
        if not isinstance(reports, dict) or not reports:
            BulletinHelper.show_info("Сначала проанализируйте чат.")
            return
        latest = list(reports.values())[-1]
        suggested = StyleProfile.from_dict(latest.get("suggested", {})) \
            if isinstance(latest, dict) else None
        if suggested is None:
            return
        self._save_profile(merge_profiles(self._current_profile(), suggested))
        BulletinHelper.show_info("Предложенный стиль применён. Проверьте его в анкете.")

    # ------------------------------------------------------------------
    # Contacts
    # ------------------------------------------------------------------

    def _contacts_page(self) -> List[Any]:
        items: List[Any] = [
            Header(text="Контакты"),
            Text(text="По умолчанию ИИ выключен для всех. Автоответ включается вручную "
                      "только для конкретного контакта."),
        ]
        if self._contacts_store is None:
            return items + [Text(text="Хранилище недоступно")]
        entries = self._contacts_store.data()
        if not isinstance(entries, dict) or not entries:
            return items + [Text(text="Пока нет настроенных контактов. "
                                      "Откройте профиль пользователя и выберите "
                                      "«Настроить ИИ для контакта».")]
        for dialog_id, entry in sorted(entries.items(), key=lambda kv: str(kv[0])):
            if not isinstance(entry, dict):
                continue
            mode = ContactMode.from_value(entry.get("mode"))
            try:
                effective = self._effective_model(int(dialog_id))
            except Exception:
                effective = None
            model_note = f" · модель: {effective.name}" if effective else " · модель: не выбрана"
            items.append(Text(
                text=f"Чат {dialog_id}",
                subtext=f"Режим: {mode.value}{model_note}"
                        + (" · особые указания" if entry.get("custom_instructions") else ""),
                create_sub_fragment=self._contact_page_factory(int(dialog_id)),
            ))
        return items

    def _contact_page_factory(self, dialog_id: int):
        def _create() -> List[Any]:
            entry = {}
            if self._contacts_store is not None:
                stored = self._contacts_store.get(str(dialog_id), {})
                if isinstance(stored, dict):
                    entry = stored
            mode = ContactMode.from_value(entry.get("mode"))
            installed = self._model_manager.installed() if self._model_manager else []
            model_items = ["Как глобально"] + [m.name for m in installed]
            current_model_id = entry.get("model_id")
            model_default = 0
            if current_model_id:
                for idx, candidate in enumerate(installed, start=1):
                    if candidate.id == current_model_id:
                        model_default = idx
                        break
            rows: List[Any] = [
                Header(text=f"Чат {dialog_id}"),
                Selector(
                    key=f"contact_mode_{dialog_id}",
                    text="Режим ИИ",
                    items=_MODE_ITEMS,
                    default=_INDEX_BY_MODE[mode],
                    on_change=lambda idx, did=dialog_id: self._on_contact_mode(did, idx),
                ),
                Selector(
                    key=f"contact_model_{dialog_id}",
                    text="Модель для этого контакта",
                    items=model_items,
                    default=model_default,
                    on_change=lambda idx, did=dialog_id: self._on_contact_model(did, idx),
                ),
                Input(
                    key=f"contact_override_{dialog_id}",
                    text="Особые указания для этого контакта",
                    default=entry.get("custom_instructions", ""),
                    on_change=lambda value, did=dialog_id: self._on_contact_override(did, value),
                ),
            ]
            effective = self._effective_model(dialog_id)
            rows.append(Text(
                text=f"Сейчас для этого контакта: {effective.name if effective else 'модель не выбрана'}",
                subtext="Если выбрано «Как глобально», используется общая модель из раздела «Модель».",
            ))
            rows.append(Text(
                text="Удалить настройки контакта (вернуть «Выключено»)",
                red=True,
                on_click=lambda _ctx, did=dialog_id: self._remove_contact(did),
            ))
            return rows
        return _create

    def _on_contact_mode(self, dialog_id: int, index: int) -> None:
        if self._contacts_store is None:
            return
        entry = self._contacts_store.get(str(dialog_id), {})
        if not isinstance(entry, dict):
            entry = {}
        entry["mode"] = _MODE_BY_INDEX[index].value
        self._contacts_store.set(str(dialog_id), entry)
        if index == _INDEX_BY_MODE[ContactMode.AUTO]:
            BulletinHelper.show_info(
                "⚠️ Автоответ включён для этого контакта: ИИ будет отправлять "
                "сообщения автоматически. Автоответ можно быстро отключить "
                "в «Пауза» или здесь же.")

    def _on_contact_model(self, dialog_id: int, index: int) -> None:
        if self._contacts_store is None:
            return
        entry = self._contacts_store.get(str(dialog_id), {})
        if not isinstance(entry, dict):
            entry = {}
        if index <= 0 or self._model_manager is None:
            entry["model_id"] = None
        else:
            installed = self._model_manager.installed()
            entry["model_id"] = installed[index - 1].id if index - 1 < len(installed) else None
        self._contacts_store.set(str(dialog_id), entry)

    def _on_contact_override(self, dialog_id: int, value: str) -> None:
        if self._contacts_store is None:
            return
        entry = self._contacts_store.get(str(dialog_id), {})
        if not isinstance(entry, dict):
            entry = {}
        entry["custom_instructions"] = value
        self._contacts_store.set(str(dialog_id), entry)

    def _remove_contact(self, dialog_id: int) -> None:
        if self._contacts_store is not None:
            data = self._contacts_store.data()
            if isinstance(data, dict) and str(dialog_id) in data:
                del data[str(dialog_id)]
                self._contacts_store.save(data)
        BulletinHelper.show_info("Настройки контакта удалены.")

    # ------------------------------------------------------------------
    # Models
    # ------------------------------------------------------------------

    def _native_dir(self) -> Optional[str]:
        """Where downloaded native libraries are stored."""
        if not getattr(self, "_base_dir", None):
            return None
        return os.path.join(self._base_dir, "native")

    def _resolve_native_source(self) -> Optional[str]:
        """Return a directory or file the engine can load libllama from.

        Order: custom path setting, downloaded engine (``native/``),
        Elyx assets, filesystem fallback next to the code.
        """
        custom = self.get_setting("native_lib_path", "")
        if custom and (os.path.isfile(custom) or os.path.isdir(custom)):
            return custom
        native_dir = self._native_dir()
        if native_dir and has_engine(native_dir):
            return native_dir
        try:
            from elyx import get_environment  # type: ignore
            assets = get_environment().get("assets")
            if assets is not None:
                abi = detect_device().abi
                for candidate in (f"libllama-{abi}.so", "libllama.so"):
                    try:
                        asset = assets[candidate]
                        if asset is not None and asset.path_str and os.path.isfile(asset.path_str):
                            return asset.path_str
                    except Exception:
                        continue
        except Exception:
            pass
        # Filesystem fallback: only when __file__ exists (the Elyx
        # importer does not define it — assets lookup above covers that).
        if "__file__" not in globals():
            return None
        abi = detect_device().abi
        try:
            base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "res")
        except Exception:
            return None
        for candidate in (f"libllama-{abi}.so", "libllama.so"):
            path = os.path.normpath(os.path.join(base, candidate))
            if os.path.isfile(path):
                return path
        return None

    def _ensure_engine_loaded(self, model: ModelInfo) -> None:
        """Load *model* into the engine (no-op if it is already loaded).

        The native library path is re-resolved on every call: the engine
        may have been downloaded after the first (failed) attempt, and a
        stale empty path must never be cached on the engine object.
        """
        if self._engine is not None and self._engine.is_loaded \
                and self._loaded_model_id == model.id:
            return
        source = self._resolve_native_source()
        if not source:
            raise EngineUnavailable(
                "libllama не найден. Скачайте движок: "
                "Настройки → «Модель» → «Движок (libllama)» → «Скачать libllama.so»."
            )
        if self._engine is not None and self._engine.is_loaded:
            try:
                self._engine.unload()
            except Exception:
                pass
        self._engine = LlamaEngine(lib_path=source)
        self._engine.load_library()
        self._engine.load_model(str(self._model_manager.path_for(model)))
        self._loaded_model_id = model.id

    # ------------------------------------------------------------------
    # Download progress bar (Custom settings row)
    # ------------------------------------------------------------------

    def _create_progress_view(self, context, list_view, current_account, class_guid, resources_provider):
        """Build the row: a real ProgressBar plus a status label."""
        layout = LinearLayout(context)
        layout.setOrientation(LinearLayout.VERTICAL)
        layout.setPadding(
            AndroidUtilities.dp(20),
            AndroidUtilities.dp(12),
            AndroidUtilities.dp(20),
            AndroidUtilities.dp(12),
        )
        bar = ProgressBar(context)
        bar.setIndeterminate(False)
        bar.setMax(100)
        bar.setProgress(0)
        layout.addView(bar, LayoutHelper.createLinear(-2, 12, Gravity.CENTER, 0, 4, 0, 4))
        label = TextView(context)
        label.setText("Загрузки нет")
        layout.addView(label, LayoutHelper.createLinear(-2, -1, Gravity.LEFT, 0, 0, 0, 0))
        return layout

    def _bind_progress_view(self, view, item, divider, adapter, list_view):
        """Register the created views and paint the current state once."""
        try:
            bar = view.getChildAt(0)
            label = view.getChildAt(1)
            if bar is not None and label is not None and (bar, label) not in self._progress_views:
                self._progress_views.append((bar, label))
        except Exception:
            pass
        self._apply_progress_ui()

    def _report_download_progress(self, done: int, total: int, label: str) -> None:
        """Worker-thread entry point: update state and repaint on UI thread."""
        self._download_progress.update(active=True, done=done, total=total, label=label)
        if run_on_ui_thread is not None:
            run_on_ui_thread(self._apply_progress_ui)
        # Text fallback for screens that cannot show the bar.
        if total:
            self.set_setting("download_status", f"{label}: {done * 100 // total}%")

    def _finish_download_progress(self, label: str) -> None:
        self._download_progress.update(active=False, label=label)
        if run_on_ui_thread is not None:
            run_on_ui_thread(self._apply_progress_ui)
        self.set_setting("download_status", label)

    def _apply_progress_ui(self) -> None:
        """UI-thread only: push the shared state into every progress row."""
        state = self._download_progress
        total = state.get("total") or 0
        if total:
            pct = int(100 * state.get("done", 0) / total)
        elif not state.get("active") and state.get("label"):
            pct = 100  # finished / cancelled / error state
        else:
            pct = 0
        done_mb = state.get("done", 0) // (1024 * 1024)
        total_mb = total // (1024 * 1024) if total else 0
        text = state.get("label") or "Загрузки нет"
        if state.get("active") and total:
            text = f"{text}: {pct}% · {done_mb} / {total_mb} МБ"
        for bar, label in list(self._progress_views):
            try:
                bar.setProgress(pct)
                label.setText(text)
            except Exception:
                pass

    def _progress_row(self):
        """A Custom row with the progress bar (None when UI widgets unavailable)."""
        if not _HAS_PROGRESS_UI:
            return None
        factory = SimpleSettingFactory(
            self._create_progress_view,
            self._bind_progress_view,
            is_clickable=False,
            is_shadow=False,
        )
        return Custom(factory=factory.instance.java)

    def _models_page(self) -> List[Any]:
        items: List[Any] = [Header(text="Модель")]
        device = detect_device()
        items.append(Text(
            text=f"Архитектура: {device.abi} · RAM: "
                 f"{device.ram_mb if device.ram_mb is not None else '?'} МБ · "
                 f"свободно: "
                 f"{(device.free_bytes // (1024 * 1024)) if device.free_bytes is not None else '?'} МБ",
        ))
        status = self.get_setting("download_status", "")
        if status:
            items.append(Text(text=status))
        if status.startswith("Загрузка"):
            items.append(Text(text="Отменить загрузку", red=True,
                               on_click=lambda _ctx: self._download_cancel.set()))
        progress_row = self._progress_row()
        if progress_row is not None:
            items.append(progress_row)
        selected = self._model_manager.selected() if self._model_manager else None
        items.append(Text(
            text=f"Текущая модель: {selected.name if selected else 'не выбрана'}",
            subtext="Генерация выполняется локально, без внешних сервисов. "
                    "Для отдельного контакта модель можно переопределить "
                    "в разделе «Контакты».",
        ))
        # ---- Engine (libllama) -----------------------------------------
        native_dir = self._native_dir()
        engine_found = bool(native_dir and has_engine(native_dir))
        items.append(Divider(text="Движок (libllama)"))
        items.append(Text(
            text=f"Движок: {'скачан' if engine_found else 'не скачан'} · "
                 f"llama.cpp {LLAMA_CPP_TAG} · {device.abi}",
            subtext="Без движка генерация невозможна. Скачивается официальный "
                    "Android-релиз llama.cpp (~64 МБ) с проверкой SHA-256.",
        ))
        if engine_found:
            items.append(Text(
                text="Удалить движок (libllama)",
                red=True,
                on_click=lambda _ctx: self._delete_native_lib_ui(),
            ))
        elif supports_download(device.abi):
            items.append(Text(
                text="Скачать libllama.so",
                icon="msg_arrow_forward",
                on_click=lambda _ctx: self._download_native_lib_ui(),
            ))
        else:
            items.append(Text(
                text="Готовая сборка движка для этой архитектуры недоступна — "
                     "соберите libllama.so через native/build.sh (Android NDK).",
                red=True,
            ))
        for model in CATALOG:
            installed = bool(self._model_manager and self._model_manager.is_installed(model))
            fits = device.fits(model)
            state = "установлена" if installed else ("подойдёт" if fits else "не рекомендуется")
            if selected is not None and selected.id == model.id:
                state += " · выбрана"
            items.append(Text(
                text=f"{model.name}",
                subtext=f"{model.approx_size_bytes // (1024 * 1024)} МБ · RAM от {model.min_ram_mb} МБ · "
                        f"{model.license} · {state}",
                create_sub_fragment=self._model_page_factory(model),
            ))
        items.append(Divider())
        items.append(Text(
            text="Удалить все скачанные модели",
            red=True,
            on_click=lambda _ctx: self._delete_all_models(),
        ))
        return items

    def _model_page_factory(self, model: ModelInfo):
        def _create() -> List[Any]:
            installed = bool(self._model_manager and self._model_manager.is_installed(model))
            rows: List[Any] = [
                Header(text=model.name),
                Text(text=f"Источник: {model.source}"),
                Text(text=f"Лицензия: {model.license}"),
                Text(text=f"Примерный размер: {model.approx_size_bytes // (1024 * 1024)} МБ, "
                          f"минимум RAM: {model.min_ram_mb} МБ"),
                Text(text=model.description),
            ]
            if installed:
                rows.append(Text(
                    text="Выбрать эту модель", icon="msg_arrow_forward",
                    on_click=lambda _ctx, m=model: self._select_model(m),
                ))
                rows.append(Text(
                    text="Проверить целостность (загрузка + тест)",
                    on_click=lambda _ctx, m=model: self._verify_selected_model(m),
                ))
                rows.append(Text(
                    text="Удалить модель", red=True,
                    on_click=lambda _ctx, m=model: self._delete_model(m),
                ))
            else:
                rows.append(Text(
                    text="Скачать модель", icon="msg_arrow_forward",
                    on_click=lambda _ctx, m=model: self._download_model(m),
                ))
            return rows
        return _create

    def _download_model(self, model: ModelInfo) -> None:
        if self._model_manager is None:
            return
        self._download_cancel.clear()
        BulletinHelper.show_info(f"Загрузка началась: {model.name}")
        run_on_queue(lambda: self._download_model_worker(model), PLUGINS_QUEUE)

    def _download_model_worker(self, model: ModelInfo) -> None:
        try:
            dest = self._model_manager.path_for(model)
            self._report_download_progress(0, 0, f"Загрузка {model.name}")

            def _progress(done: int, total: int) -> None:
                self._report_download_progress(done, total, f"Загрузка {model.name}")

            download_file(model.url, dest, progress_cb=_progress, cancel=self._download_cancel)
            if not verify_file(dest, expected_size=None, expected_sha256=model.sha256):
                delete_file(str(dest))
                self._finish_download_progress("Ошибка проверки файла модели.")
                BulletinHelper.show_info("Загрузка завершена, но проверка файла не пройдена.")
                return
            self._finish_download_progress(f"Скачано: {model.name}")
            BulletinHelper.show_info(f"Модель {model.name} скачана. Выберите её в списке.")
        except Exception as exc:
            if exc.__class__.__name__ == "DownloadCancelled":
                self._finish_download_progress("Загрузка отменена.")
            else:
                self.logger.exception("Model download failed")
                self._finish_download_progress("Ошибка загрузки модели.")
            BulletinHelper.show_info("Загрузка модели прервана.")

    def _select_model(self, model: ModelInfo) -> None:
        if self._model_manager is None:
            return
        self._model_manager.select(model.id)
        self.set_setting("selected_model_id", model.id)
        run_on_queue(lambda: self._load_engine_worker(model), PLUGINS_QUEUE)

    def _load_engine_worker(self, model: ModelInfo) -> None:
        try:
            self._ensure_engine_loaded(model)
            self.set_setting("engine_status", f"загружена: {model.name}")
            BulletinHelper.show_info("Модель загружена локально. Автоответы работают без интернета.")
        except Exception as exc:
            self.logger.exception("Failed to load local model")
            # Show the concrete reason on the settings screens instead of
            # a generic hint, so the user can tell what is missing.
            reason = f"{exc.__class__.__name__}: {exc}"[:160]
            self.set_setting("engine_status", f"ошибка: {reason}")
            BulletinHelper.show_info(f"Не удалось загрузить модель: {reason}")

    def _verify_selected_model(self, model: ModelInfo) -> None:
        if self._model_manager is None:
            return
        run_on_queue(lambda: self._verify_worker(model), PLUGINS_QUEUE)

    def _verify_worker(self, model: ModelInfo) -> None:
        try:
            if not verify_file(self._model_manager.path_for(model), expected_sha256=model.sha256):
                BulletinHelper.show_info("Проверка файла не пройдена.")
                return
            self._ensure_engine_loaded(model)
            ok = self._engine.health_check() if self._engine else False
            BulletinHelper.show_info(
                "Модель прошла проверку загрузки и генерации." if ok
                else "Файл есть, но модель не прошла тест генерации.")
        except Exception as exc:
            self.logger.exception("Model verification failed")
            BulletinHelper.show_info(f"Проверка модели не пройдена: {exc}")

    def _delete_model(self, model: ModelInfo) -> None:
        if self._model_manager is None:
            return
        if self._model_manager.selected_model_id == model.id and self._engine is not None:
            try:
                self._engine.unload()
            except Exception:
                pass
            self._loaded_model_id = None
        if self._model_manager.delete(model):
            self.set_setting("selected_model_id", self._model_manager.selected_model_id)
            BulletinHelper.show_info(f"Модель {model.name} удалена.")
        else:
            BulletinHelper.show_info("Модель не найдена.")

    def _download_native_lib_ui(self) -> None:
        native_dir = self._native_dir()
        if not native_dir:
            BulletinHelper.show_info("Хранилище недоступно.")
            return
        self._download_cancel.clear()
        BulletinHelper.show_info("Загрузка libllama началась.")
        run_on_queue(lambda: self._download_native_lib_worker(native_dir), PLUGINS_QUEUE)

    def _download_native_lib_worker(self, native_dir: str) -> None:
        try:
            self._report_download_progress(0, 0, "Загрузка libllama")

            def _progress(done: int, total: int) -> None:
                self._report_download_progress(done, total, "Загрузка libllama")

            download_native_lib(
                native_dir, progress_cb=_progress, cancel=self._download_cancel)
            self._finish_download_progress("Движок libllama скачан.")
            BulletinHelper.show_info(
                "Движок libllama скачан. Теперь можно выбрать модель.")
        except Exception as exc:
            if exc.__class__.__name__ == "DownloadCancelled":
                self._finish_download_progress("Загрузка движка отменена.")
            else:
                self.logger.exception("Native engine download failed")
                self._finish_download_progress("Ошибка загрузки движка.")
            BulletinHelper.show_info("Загрузка движка прервана.")

    def _delete_native_lib_ui(self) -> None:
        native_dir = self._native_dir()
        if not native_dir:
            return
        if self._engine is not None:
            try:
                self._engine.unload()
            except Exception:
                pass
            self._engine = None
            self._loaded_model_id = None
        if delete_native_lib(native_dir):
            BulletinHelper.show_info("Движок libllama удалён.")
        else:
            BulletinHelper.show_info("Движок не найден.")

    def _delete_all_models(self) -> None:
        if self._model_manager is None:
            return
        if self._engine is not None:
            try:
                self._engine.unload()
            except Exception:
                pass
            self._loaded_model_id = None
        for model in CATALOG:
            self._model_manager.delete(model)
        self.set_setting("selected_model_id", None)
        BulletinHelper.show_info("Все скачанные модели удалены.")

    # ------------------------------------------------------------------
    # Data / privacy
    # ------------------------------------------------------------------

    def _data_page(self) -> List[Any]:
        return [
            Header(text="Данные и приватность"),
            Text(text="Все настройки, стиль и черновики хранятся только на этом устройстве. "
                      "Переписки и запросы во внешние ИИ-сервисы не отправляются, "
                      "телеметрии нет."),
            Text(text="Удалить профиль стиля", red=True,
                 on_click=lambda _ctx: self._wipe("style")),
            Text(text="Удалить настройки контактов", red=True,
                 on_click=lambda _ctx: self._wipe("contacts")),
            Text(text="Удалить черновики", red=True,
                 on_click=lambda _ctx: self._wipe("drafts")),
            Text(text="Удалить весь локальный кэш", red=True,
                 on_click=lambda _ctx: self._wipe("all")),
        ]

    def _wipe(self, what: str) -> None:
        stores = {
            "style": self._style_store,
            "contacts": self._contacts_store,
            "drafts": self._drafts_store,
        }
        if what == "all":
            for store in stores.values():
                if store is not None:
                    store.delete()
            self._cache = LocalChatCache()
            self._init_stores()
            BulletinHelper.show_info("Все локальные данные плагина удалены.")
            return
        store = stores.get(what)
        if store is not None and store.delete():
            self._init_stores()
        BulletinHelper.show_info("Данные удалены.")

    # ------------------------------------------------------------------
    # Main settings screen
    # ------------------------------------------------------------------

    def create_settings(self) -> List[Any]:
        engine_status = self.get_setting("engine_status", "не загружена")
        selected = self._model_manager.selected() if self._model_manager else None
        current_model = selected.name if selected else "не выбрана"
        return [
            Header(text="Локальный ИИ-ассистент"),
            Text(
                text="Автоответ выключен по умолчанию. Для каждого контакта выберите режим: "
                     "«Выключено», «Предлагать черновики» или «Отвечать автоматически».",
                subtext=f"Текущая модель: {current_model} · статус: {engine_status}",
            ),
            Switch(
                key="enabled", text="Включить ИИ-ассистент", default=True,
                on_change=lambda value: self.set_setting("enabled", value),
            ),
            Switch(
                key="paused", text="⏸ Пауза ИИ (быстрое отключение)", default=False,
                subtext="При паузе ИИ ничему не отвечает и не создаёт черновики.",
                on_change=lambda value: self.set_setting("paused", value, reload_settings=True),
            ),
            Switch(
                key="allow_group_auto", text="Разрешить автоответ в группах", default=False,
                subtext="По умолчанию группы никогда не отвечают автоматически.",
                on_change=lambda value: self.set_setting("allow_group_auto", value),
            ),
            Switch(
                key="notify_contact", text="Сообщать собеседнику об ИИ", default=False,
                subtext="Добавляет подпись «— отправлено с помощью ИИ-ассистента» к ответам.",
                on_change=lambda value: self.set_setting("notify_contact", value),
            ),
            Selector(
                key="context_size_idx", text="Число последних сообщений в контексте",
                items=[str(v) for v in _CONTEXT_OPTIONS], default=1,
                on_change=lambda idx: self.set_setting("context_size_idx", idx),
            ),
            Selector(
                key="cooldown_idx", text="Пауза между автоответами (сек)",
                items=[str(v) for v in _COOLDOWN_OPTIONS], default=1,
                on_change=lambda idx: self.set_setting("cooldown_idx", idx),
            ),
            Selector(
                key="hourly_idx", text="Максимум автоответов в час на контакт",
                items=[str(v) for v in _HOURLY_OPTIONS], default=2,
                on_change=lambda idx: self.set_setting("hourly_idx", idx),
            ),
            Divider(),
            Text(text="Модели", icon="msg_list",
                 create_sub_fragment=self._models_page),
            Text(text="Стиль общения", icon="msg_text",
                 create_sub_fragment=self._style_page),
            Text(text="Контакты", icon="msg_list",
                 create_sub_fragment=self._contacts_page),
            Text(text="Черновики", icon="msg_text",
                 create_sub_fragment=self._drafts_page),
            Text(text="Данные и приватность", icon="msg_settings",
                 create_sub_fragment=self._data_page),
            Divider(),
            Input(
                key="native_lib_path", text="Путь к libllama.so (необязательно)",
                default="", subtext="По умолчанию ищется в assets плагина.",
                on_change=lambda value: self.set_setting("native_lib_path", value),
            ),
        ]
