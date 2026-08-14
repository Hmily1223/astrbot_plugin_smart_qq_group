from __future__ import annotations

from typing import Any


def raw_value(raw: Any, key: str, default: Any = None) -> Any:
    if raw is None:
        return default
    getter = getattr(raw, "get", None)
    if callable(getter):
        return getter(key, default)
    return getattr(raw, key, default)


class OneBotActions:
    """Narrow OneBot v11 action adapter with feature detection."""

    @staticmethod
    def available(event: Any) -> bool:
        return event.get_platform_name() == "aiocqhttp" and hasattr(event, "bot")

    @classmethod
    async def call(cls, event: Any, action: str, **params: Any) -> bool:
        if not cls.available(event):
            return False
        await event.bot.call_action(action, **params)
        return True

    @classmethod
    async def delete_message(cls, event: Any) -> bool:
        message_id = getattr(event.message_obj, "message_id", None)
        if message_id in (None, ""):
            return False
        return await cls.call(event, "delete_msg", message_id=message_id)

    @classmethod
    async def mute_member(cls, event: Any, user_id: str, duration_seconds: int) -> bool:
        return await cls.call(
            event,
            "set_group_ban",
            group_id=int(event.get_group_id()),
            user_id=int(user_id),
            duration=max(0, min(int(duration_seconds), 2_592_000)),
        )

    @classmethod
    async def kick_member(
        cls, event: Any, user_id: str, reject_add_request: bool = False
    ) -> bool:
        return await cls.call(
            event,
            "set_group_kick",
            group_id=int(event.get_group_id()),
            user_id=int(user_id),
            reject_add_request=reject_add_request,
        )

    @classmethod
    async def whole_group_mute(cls, event: Any, enabled: bool) -> bool:
        return await cls.call(
            event,
            "set_group_whole_ban",
            group_id=int(event.get_group_id()),
            enable=bool(enabled),
        )
