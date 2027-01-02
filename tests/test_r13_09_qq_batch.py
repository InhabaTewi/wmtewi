import asyncio

import pytest

from packages.channels.qq import onebot_to_channel_message
from packages.channels.qq_batch import QQBatcher
from packages.schemas.qq import OneBotEvent


def inbound(message_id, *, bot="100", user="200", group=None, content="short"):
    return onebot_to_channel_message(
        OneBotEvent(
            post_type="message", message_type="group" if group else "private", group_id=group,
            self_id=bot, user_id=user, message_id=message_id, message=content,
        ),
        group_enabled=True, group_allowlist={group} if group else set(), require_group_mention=False,
    )


@pytest.fixture
def collect():
    batcher = QQBatcher()

    async def submit(item, *, window=0.04, max_wait=0.1, max_items=3):
        return await batcher.collect(item, window=window, max_wait=max_wait, max_items=max_items)

    return batcher, submit


@pytest.mark.asyncio
async def test_caps_batch_and_retains_order_and_ids(collect):
    _, submit = collect
    items = [inbound(str(index)) for index in (3, 1, 2)]
    leader = asyncio.create_task(submit(items[0], window=1, max_wait=3))
    await asyncio.sleep(0)
    assert await submit(items[1]) == ()
    assert await submit(items[1]) == ()
    assert await submit(items[2]) == ()
    assert await asyncio.wait_for(leader, 0.5) == tuple(items)


@pytest.mark.parametrize("scope", [{"user": "201"}, {"bot": "101"}, {"group": "300"}])
@pytest.mark.asyncio
async def test_different_scope_never_merges(collect, scope):
    _, submit = collect
    items = [inbound("1"), inbound("1", **scope)]
    assert await asyncio.gather(*(submit(item) for item in items)) == [(item,) for item in items]


@pytest.mark.asyncio
async def test_recall_and_long_message_flush(collect):
    batcher, submit = collect
    first, second, long = inbound("1"), inbound("2"), inbound("3", content="x" * 257)
    leader = asyncio.create_task(submit(first, window=1, max_wait=3))
    await asyncio.sleep(0)
    assert await submit(second) == ()
    batcher.recall(OneBotEvent(
        post_type="notice", notice_type="friend_recall", self_id="100",
        user_id="200", message_id="1",
    ))
    assert await submit(long) == (long,)
    assert await asyncio.wait_for(leader, 0.5) == (second,)


@pytest.mark.asyncio
async def test_max_wait_bounds_trailing_window(collect):
    _, submit = collect
    lead = inbound("1")
    loop = asyncio.get_running_loop()
    start = loop.time()
    leader = asyncio.create_task(submit(lead, window=0.2, max_wait=0.08))
    await asyncio.sleep(0.02)
    assert await submit(inbound("2")) == ()
    await asyncio.sleep(0.02)
    assert await submit(inbound("3"), max_items=5) == ()
    assert [item.message_id for item in await asyncio.wait_for(leader, 0.15)] == ["1", "2", "3"]
    assert loop.time() - start >= 0.075
