"""Matrix: a human reply in a thread whose root this bot authored (e.g. a cron-delivered
notification) needs no @mention and carries the root text as reply context; threads rooted
elsewhere keep the mention gate."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.gateway.test_matrix_command_gate import BOT_A, BOT_B, HUMAN, ROOT, _bot, _send

ROOT_TEXT = "From sophia: TEST - reply A or B\nTask: t_17451bb9"


def _adapter(user_id, root_author):
    adapter = _bot(user_id, root_author=root_author, require_mention=True)
    adapter._threads._threads.clear()  # not yet "joined": only root ownership can open the gate
    adapter._require_mention = True
    adapter._client.get_event = AsyncMock(
        return_value=SimpleNamespace(sender=root_author, content={"body": ROOT_TEXT}))
    return adapter


@pytest.mark.asyncio
async def test_reply_in_own_root_thread_needs_no_mention():
    adapter = _adapter(BOT_A, BOT_A)
    event = await _send(adapter, "ok 1")
    assert event is not None
    assert event.text == "ok 1"


@pytest.mark.asyncio
async def test_root_text_attached_once_per_thread():
    adapter = _adapter(BOT_A, BOT_A)
    first = await _send(adapter, "ok 1", event_id="$e1")
    second = await _send(adapter, "and also B", event_id="$e2")
    assert first.reply_to_text == ROOT_TEXT
    assert first.reply_to_message_id == ROOT
    assert second is not None and second.reply_to_text is None


@pytest.mark.asyncio
async def test_other_bots_thread_still_needs_mention():
    adapter = _adapter(BOT_B, BOT_A)  # root authored by bot A, we are bot B
    assert await _send(adapter, "ok 1") is None


@pytest.mark.asyncio
async def test_human_rooted_thread_still_needs_mention():
    adapter = _adapter(BOT_A, HUMAN)
    assert await _send(adapter, "ok 1") is None


@pytest.mark.asyncio
async def test_explicit_mention_in_foreign_thread_still_works():
    adapter = _adapter(BOT_B, BOT_A)
    event = await _send(adapter, "ok 1", mentions=[BOT_B])
    assert event is not None
