"""Chat history: local ring cache + on-demand TL history fetch.

The local cache is fed by ``TL_updateNewMessage`` hooks and is the primary
source for reply context. Full history (used only for style analysis of
chats the user explicitly selected) is fetched with
``TL_messages_getHistory`` through the documented ``client_utils.send_request``
helper. This module itself imports no SDK code: the ``TLRPC`` class is
passed in by the plugin shell, which keeps the request builder testable.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

MAX_DIALOGS = 20
MAX_MESSAGES_PER_DIALOG = 200


@dataclass
class HistoryMessage:
    dialog_id: int
    message_id: int
    sender_id: int
    text: str
    is_out: bool
    date: int = 0


class LocalChatCache:
    """Bounded per-dialog ring of recent messages (in-memory, serialisable)."""

    def __init__(self, max_dialogs: int = MAX_DIALOGS, max_per_dialog: int = MAX_MESSAGES_PER_DIALOG):
        self._dialogs: "OrderedDict[int, List[HistoryMessage]]" = OrderedDict()
        self._max_dialogs = max_dialogs
        self._max_per_dialog = max_per_dialog

    def add(self, message: HistoryMessage) -> None:
        bucket = self._dialogs.setdefault(message.dialog_id, [])
        if bucket and bucket[-1].message_id == message.message_id:
            return  # duplicate delivery of the same update
        bucket.append(message)
        if len(bucket) > self._max_per_dialog:
            del bucket[: len(bucket) - self._max_per_dialog]
        self._dialogs.move_to_end(message.dialog_id)
        while len(self._dialogs) > self._max_dialogs:
            self._dialogs.popitem(last=False)

    def recent(self, dialog_id: int, limit: int) -> List[HistoryMessage]:
        bucket = self._dialogs.get(dialog_id, [])
        return list(bucket[-max(0, limit):])

    def outgoing_texts(self, dialog_id: int) -> List[str]:
        return [m.text for m in self._dialogs.get(dialog_id, []) if m.is_out and m.text]

    def user_already_replied(self, dialog_id: int, incoming_message_id: int) -> bool:
        """True if an outgoing message exists after the incoming one."""
        for m in self._dialogs.get(dialog_id, []):
            if m.message_id == incoming_message_id:
                continue
            if m.is_out and m.date and m.message_id > incoming_message_id:
                return True
        return False

    def to_dict(self) -> Dict[str, List[Dict]]:
        return {
            str(dialog_id): [
                {
                    "message_id": m.message_id,
                    "sender_id": m.sender_id,
                    "text": m.text,
                    "is_out": m.is_out,
                    "date": m.date,
                }
                for m in bucket
            ]
            for dialog_id, bucket in self._dialogs.items()
        }

    @classmethod
    def from_dict(cls, data: Any) -> "LocalChatCache":
        cache = cls()
        if not isinstance(data, dict):
            return cache
        for dialog_key, bucket in data.items():
            try:
                dialog_id = int(dialog_key)
            except (TypeError, ValueError):
                continue
            if not isinstance(bucket, list):
                continue
            for item in bucket:
                if not isinstance(item, dict):
                    continue
                try:
                    cache.add(HistoryMessage(
                        dialog_id=dialog_id,
                        message_id=int(item.get("message_id", 0)),
                        sender_id=int(item.get("sender_id", 0)),
                        text=str(item.get("text", "")),
                        is_out=bool(item.get("is_out", False)),
                        date=int(item.get("date", 0) or 0),
                    ))
                except (TypeError, ValueError):
                    continue
        return cache


# ---------------------------------------------------------------------------
# Peer / dialog helpers
# ---------------------------------------------------------------------------


def peer_to_dialog_id(peer: Any) -> Optional[int]:
    """Convert a TL_peer* object (or raw id) to a dialog id.

    Users: ``user_id``; chats: ``-chat_id``; channels: ``-100[channel_id]``.
    """
    if peer is None:
        return None
    if isinstance(peer, int):
        return peer
    cls_name = type(peer).__name__
    if cls_name == "TL_peerUser":
        return int(getattr(peer, "user_id", 0) or 0)
    if cls_name == "TL_peerChat":
        value = int(getattr(peer, "chat_id", 0) or 0)
        return -value if value > 0 else value
    if cls_name == "TL_peerChannel":
        value = int(getattr(peer, "channel_id", 0) or 0)
        return -(10**12 + value) if value > 0 else value
    # Fallback: try common attribute names.
    for attr, transform in (("user_id", lambda v: v), ("chat_id", lambda v: -v),
                            ("channel_id", lambda v: -(10**12 + v))):
        value = getattr(peer, attr, None)
        if isinstance(value, int) and value:
            return transform(value)
    return None


def build_input_peer(tl_rpc: Any, *, user_id: int, access_hash: int,
                     chat_id: int = 0, channel_id: int = 0) -> Any:
    """Build a TL_inputPeer* object from cached user/chat data."""
    if channel_id:
        return tl_rpc.TL_inputPeerChannel(channel_id=channel_id, access_hash=access_hash)
    if chat_id:
        return tl_rpc.TL_inputPeerChat(chat_id=chat_id)
    return tl_rpc.TL_inputPeerUser(user_id=user_id, access_hash=access_hash)


def build_get_history_request(
    tl_rpc: Any,
    *,
    input_peer: Any,
    limit: int = 50,
    offset_id: int = 0,
    offset_date: int = 0,
) -> Any:
    """Create a ``TL_messages_getHistory`` request (documented TL API)."""
    request = tl_rpc.TL_messages_getHistory()
    request.peer = input_peer
    request.offset_id = offset_id
    request.offset_date = offset_date
    request.add_time = False
    request.limit = max(1, min(100, limit))
    request.max_id = 0
    request.min_id = 0
    request.hash = 0
    return request


def parse_history_response(response: Any, *, my_user_id: int) -> List[HistoryMessage]:
    """Normalise a ``TL_messages_messages`` response into HistoryMessage list.

    Returns messages in chronological order (oldest first). Unknown shapes
    yield an empty list instead of raising — the caller then falls back to
    the local cache.
    """
    raw = getattr(response, "messages", None)
    if not isinstance(raw, (list, tuple)):
        return []
    parsed: List[HistoryMessage] = []
    for item in raw:
        text = getattr(item, "message", None)
        if not isinstance(text, str) or not text:
            continue  # media-only / service messages carry no text
        message_id = int(getattr(item, "id", 0) or 0)
        date = int(getattr(item, "date", 0) or 0)
        is_out = bool(getattr(item, "out", False))
        sender = getattr(item, "from_id", None)
        sender_id = peer_to_dialog_id(sender) if sender is not None else 0
        if is_out:
            sender_id = my_user_id
        parsed.append(HistoryMessage(
            dialog_id=0,  # caller fills this in
            message_id=message_id,
            sender_id=sender_id,
            text=text,
            is_out=is_out,
            date=date,
        ))
    parsed.sort(key=lambda m: (m.date, m.message_id))
    return parsed


def fetch_history(
    *,
    send_request_fn: Callable,
    tl_rpc: Any,
    input_peer: Any,
    dialog_id: int,
    my_user_id: int,
    limit: int,
    on_result: Callable[[List[HistoryMessage]], None],
    account: Optional[int] = None,
) -> None:
    """Async history fetch; ``on_result`` receives chronological messages."""

    def _callback(response: Any, error: Any) -> None:
        if error is not None:
            on_result([])
            return
        messages = parse_history_response(response, my_user_id=my_user_id)
        for message in messages:
            message.dialog_id = dialog_id
        on_result(messages)

    request = build_get_history_request(tl_rpc, input_peer=input_peer, limit=limit)
    if account is None:
        send_request_fn(request, _callback)
    else:
        send_request_fn(request, _callback, account=account)
