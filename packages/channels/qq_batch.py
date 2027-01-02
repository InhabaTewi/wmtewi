import asyncio
from dataclasses import dataclass, field

from packages.channels.qq import OneBotAdaptation
from packages.schemas.qq import OneBotEvent


@dataclass
class _Batch:
    items: list[OneBotAdaptation]
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    released: asyncio.Event = field(default_factory=asyncio.Event)
    updated: float = 0
    sealed: bool = False
    recalled: set[str] = field(default_factory=set)


class QQBatcher:
    """Collect overlapping webhook requests in a single Core process."""

    def __init__(self) -> None:
        self._pending: dict[tuple[str, str], _Batch] = {}

    def recall(self, event: OneBotEvent) -> None:
        if event.notice_type not in {"friend_recall", "group_recall"} or not (
            event.self_id and event.user_id and event.message_id
        ):
            return
        scope = (
            f"group:{event.group_id}:user:{event.user_id}" if event.notice_type == "group_recall"
            else f"private:{event.user_id}"
        )
        batch = self._pending.get((event.self_id, scope))
        if batch is not None:
            remaining = [item for item in batch.items if item.message_id != event.message_id]
            if len(remaining) != len(batch.items):
                batch.recalled.add(event.message_id)
                batch.items[:] = remaining
                batch.changed.set()

    async def collect(
        self, item: OneBotAdaptation, *, window: float, max_wait: float, max_items: int,
    ) -> tuple[OneBotAdaptation, ...]:
        message = item.message
        assert message is not None
        if not window or not item.bot_id or not item.message_id:
            return (item,)
        key = (item.bot_id, message.channel_session_key)
        loop = asyncio.get_running_loop()
        now = loop.time()
        batch = self._pending.get(key)
        if batch is not None and item.message_id in batch.recalled:
            return ()
        if batch is not None and any(
            existing.message is not None and existing.message.raw_event_id == message.raw_event_id
            for existing in batch.items
        ):
            return ()
        if len(message.content) > 256:
            if batch is not None:
                batch.sealed = True
                batch.changed.set()
                await batch.released.wait()
            return (item,)
        if batch is not None and not batch.sealed:
            batch.items.append(item)
            batch.updated = now
            batch.sealed = len(batch.items) >= max_items
            batch.changed.set()
            return ()
        batch = _Batch([item], updated=now)
        self._pending[key] = batch
        try:
            while batch.items and not batch.sealed:
                delay = min(now + max_wait, batch.updated + window) - loop.time()
                if delay <= 0:
                    break
                try:
                    await asyncio.wait_for(batch.changed.wait(), timeout=delay)
                except TimeoutError:
                    break
                batch.changed.clear()
            return tuple(batch.items)
        finally:
            if self._pending.get(key) is batch:
                del self._pending[key]
            batch.released.set()
