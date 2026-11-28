"""Notify subscriptions must not stamp a room/thread origin as chat_type 'dm'.

Regression: ``add_notify_sub`` stored ``chat_type or "dm"``, so a Matrix room
subscription created without ``--chat-type`` became ``dm`` with an empty
thread_id and was delivered to the room root instead of the thread.
"""

import argparse
import logging
from pathlib import Path

import pytest

from hermes_cli import kanban as kc
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_notify as kbn

ROOM = "!room:example.org"
THREAD = "$thread-root-event"


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


@pytest.fixture
def conn_task(kanban_home):
    conn = kbc.connect()
    try:
        yield conn, kb.create_task(conn, title="notify routing", assignee="worker")
    finally:
        conn.close()


def _only_sub(conn, tid):
    subs = kbn.list_notify_subs(conn, tid)
    assert len(subs) == 1
    return subs[0]


def test_matrix_thread_without_chat_type_is_thread(conn_task):
    conn, tid = conn_task
    warnings = []
    kbn.add_notify_sub(
        conn, task_id=tid, platform="matrix", chat_id=ROOM, thread_id=THREAD,
        on_warning=warnings.append,
    )
    sub = _only_sub(conn, tid)
    assert sub["chat_type"] == "thread"
    assert sub["thread_id"] == THREAD
    assert warnings == []


def test_matrix_room_without_chat_type_or_thread_is_not_dm_and_warns(conn_task):
    conn, tid = conn_task
    warnings = []
    kbn.add_notify_sub(conn, task_id=tid, platform="matrix", chat_id=ROOM, on_warning=warnings.append)
    sub = _only_sub(conn, tid)
    assert sub["chat_type"] != "dm"
    assert sub["chat_type"] == "group"
    assert not sub["thread_id"]
    assert len(warnings) == 1
    assert "room root" in warnings[0] and ROOM in warnings[0]


def test_default_warning_goes_to_logger(conn_task, caplog):
    conn, tid = conn_task
    with caplog.at_level(logging.WARNING, logger=kbn.logger.name):
        kbn.add_notify_sub(conn, task_id=tid, platform="matrix", chat_id=ROOM)
    assert any("room root" in r.getMessage() for r in caplog.records)


def test_explicit_dm_stays_dm_without_warning(conn_task):
    conn, tid = conn_task
    warnings = []
    kbn.add_notify_sub(
        conn, task_id=tid, platform="matrix", chat_id=ROOM, chat_type="dm", on_warning=warnings.append,
    )
    assert _only_sub(conn, tid)["chat_type"] == "dm"
    assert warnings == []


def test_explicit_group_in_thread_is_preserved(conn_task):
    """Gateway auto-subscribe passes the adapter's chat_type ('group') with the
    thread id; it must be kept verbatim so the replayed session key matches."""
    conn, tid = conn_task
    kbn.add_notify_sub(conn, task_id=tid, platform="matrix", chat_id=ROOM, chat_type="group", thread_id=THREAD)
    sub = _only_sub(conn, tid)
    assert (sub["chat_type"], sub["thread_id"]) == ("group", THREAD)


def test_explicit_group_room_root_warns_but_keeps_type(conn_task):
    conn, tid = conn_task
    warnings = []
    kbn.add_notify_sub(
        conn, task_id=tid, platform="matrix", chat_id=ROOM, chat_type="group", on_warning=warnings.append,
    )
    assert _only_sub(conn, tid)["chat_type"] == "group"
    assert len(warnings) == 1


def test_non_room_platform_keeps_legacy_dm_default(conn_task):
    conn, tid = conn_task
    warnings = []
    kbn.add_notify_sub(conn, task_id=tid, platform="telegram", chat_id="12345", on_warning=warnings.append)
    assert _only_sub(conn, tid)["chat_type"] == "dm"
    assert warnings == []


def test_resubscribe_without_chat_type_leaves_existing_value(conn_task):
    """The inferred type applies to NEW rows only; an omitted chat_type on an
    existing row must not be overwritten by the inference."""
    conn, tid = conn_task
    kbn.add_notify_sub(conn, task_id=tid, platform="matrix", chat_id=ROOM, chat_type="dm")
    kbn.add_notify_sub(conn, task_id=tid, platform="matrix", chat_id=ROOM, on_warning=lambda _m: None)
    assert _only_sub(conn, tid)["chat_type"] == "dm"


def _run_cli(argv):
    parser = argparse.ArgumentParser()
    kc.build_parser(parser.add_subparsers(dest="command"))
    return kc.kanban_command(parser.parse_args(["kanban", "notify-subscribe", *argv]))


def test_cli_notify_subscribe_records_thread(kanban_home, capsys):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="cli thread", assignee="worker")
    assert _run_cli([tid, "--platform", "matrix", "--chat-id", ROOM, "--thread-id", THREAD]) == 0
    assert "warning" not in capsys.readouterr().err
    with kbc.connect() as conn:
        sub = _only_sub(conn, tid)
    assert (sub["chat_type"], sub["thread_id"]) == ("thread", THREAD)


def test_cli_notify_subscribe_room_without_thread_warns_on_stderr(kanban_home, capsys):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="cli room", assignee="worker")
    assert _run_cli([tid, "--platform", "matrix", "--chat-id", ROOM]) == 0
    err = capsys.readouterr().err
    assert err.startswith("warning:") and "room root" in err
    with kbc.connect() as conn:
        assert _only_sub(conn, tid)["chat_type"] != "dm"


def test_cli_notify_subscribe_dm_stays_dm(kanban_home, capsys):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="cli dm", assignee="worker")
    assert _run_cli([tid, "--platform", "matrix", "--chat-id", ROOM, "--chat-type", "dm"]) == 0
    assert "warning" not in capsys.readouterr().err
    with kbc.connect() as conn:
        assert _only_sub(conn, tid)["chat_type"] == "dm"
