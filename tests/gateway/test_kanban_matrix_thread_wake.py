"""Matrix kanban threads: the wake lands in the thread's own session, and Matrix subs wake by default."""
from pathlib import Path

import pytest

from gateway.kanban_watchers_notifier import _wake_chat_type
from gateway.session import SessionSource, build_session_key
from gateway.config import Platform
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_notify as kbn

ROOM = "!NoTlaR5APy5NWVP47ASq0fb15RBfTfEUUVOjaOGvNos"
THREAD = "$_rQ_e98fJqGlBtIxMCdkiFZaTF_n-g2EHblCwQVn8b0"


def test_matrix_thread_wake_uses_group_key():
    assert _wake_chat_type("matrix", "thread", THREAD) == "group"


def test_matrix_wake_key_matches_inbound_thread_key():
    inbound = SessionSource(platform=Platform.MATRIX, chat_id=ROOM, chat_type="group",
                            thread_id=THREAD, user_id="@webbugt:matrix.org")
    wake = SessionSource(platform=Platform.MATRIX, chat_id=ROOM,
                         chat_type=_wake_chat_type("matrix", "thread", THREAD),
                         thread_id=THREAD, user_id="@webbugt:matrix.org")
    assert build_session_key(wake) == build_session_key(inbound)


@pytest.mark.parametrize("platform,chat_type,thread", [
    ("matrix", "thread", None),   # no thread: keep as stored
    ("matrix", "group", THREAD),  # already group
    ("telegram", "thread", "42"), # other platforms keep their own shape
    ("discord", "thread", "42"),
])
def test_other_cases_are_unchanged(platform, chat_type, thread):
    assert _wake_chat_type(platform, chat_type, thread) == chat_type


@pytest.fixture
def conn(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    with kbc.connect() as c:
        yield c


def _mode(conn, platform, thread):
    task = kb.create_task(conn, title="t", assignee="worker")
    kbn.add_notify_sub(conn, task_id=task, platform=platform, chat_id=ROOM, thread_id=thread,
                       chat_type="thread")
    row = conn.execute("SELECT delivery_mode FROM kanban_notify_subs WHERE task_id=?", (task,)).fetchone()
    return row["delivery_mode"]


def test_matrix_thread_sub_defaults_to_notify_plus_wake(conn):
    assert _mode(conn, "matrix", THREAD) == "notify+wake"


def test_other_platform_sub_still_defaults_to_notify(conn):
    assert _mode(conn, "telegram", "42") == "notify"


def test_explicit_mode_wins_for_matrix(conn):
    task = kb.create_task(conn, title="t", assignee="worker")
    kbn.add_notify_sub(conn, task_id=task, platform="matrix", chat_id=ROOM, thread_id=THREAD,
                       chat_type="thread", delivery_mode="notify")
    row = conn.execute("SELECT delivery_mode FROM kanban_notify_subs WHERE task_id=?", (task,)).fetchone()
    assert row["delivery_mode"] == "notify"
