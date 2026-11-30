"""Tests for terminal.background_max_runtime_seconds (ProcessRegistry._enforce_max_runtime).

Covers: overdue sessions are killed, young sessions are left alone, 0 disables the cap,
and a real spawned wrapper+child tree is fully gone after the sweep.
"""

import time
from unittest.mock import MagicMock

import psutil
import pytest

from tools.process_registry import ProcessRegistry, ProcessSession


@pytest.fixture()
def registry(monkeypatch):
    monkeypatch.setattr("hermes_cli.process_identity._update_supervised_pgids",
                        lambda verb, pgids: None)
    return ProcessRegistry()


def _running_session(sid, started_at, command="sleep 600"):
    return ProcessSession(id=sid, command=command, task_id="t1",
                          started_at=started_at, exited=False)


def test_overdue_session_is_killed_and_young_session_is_not(registry, monkeypatch):
    monkeypatch.setattr(ProcessRegistry, "_background_max_runtime_seconds",
                        staticmethod(lambda: 100.0))
    now = 10_000.0
    old = _running_session("proc_old", started_at=now - 101)
    young = _running_session("proc_young", started_at=now - 99)
    registry._running = {old.id: old, young.id: young}
    kill = MagicMock(return_value={"status": "killed"})
    monkeypatch.setattr(registry, "kill_process", kill)

    killed = registry._enforce_max_runtime(now)

    assert killed == ["proc_old"]
    kill.assert_called_once_with("proc_old", source="max_runtime", consume_output=False)


def test_zero_disables_the_cap(registry, monkeypatch):
    monkeypatch.setattr(ProcessRegistry, "_background_max_runtime_seconds",
                        staticmethod(lambda: 0.0))
    old = _running_session("proc_old", started_at=1.0)
    registry._running = {old.id: old}
    kill = MagicMock()
    monkeypatch.setattr(registry, "kill_process", kill)

    assert registry._enforce_max_runtime(time.time()) == []
    kill.assert_not_called()


def test_exited_session_is_not_killed_again(registry, monkeypatch):
    monkeypatch.setattr(ProcessRegistry, "_background_max_runtime_seconds",
                        staticmethod(lambda: 1.0))
    done = _running_session("proc_done", started_at=1.0)
    done.exited = True
    registry._running = {done.id: done}
    kill = MagicMock()
    monkeypatch.setattr(registry, "kill_process", kill)

    assert registry._enforce_max_runtime(time.time()) == []
    kill.assert_not_called()


def test_real_wrapper_and_child_tree_is_killed_by_the_sweep(registry, monkeypatch):
    """Real spawn: bash -lic wrapper -> sleep. The sweep must stop the whole tree."""
    # Cap held high while the child starts: the live tick thread would otherwise race the test.
    limit = [600.0]
    monkeypatch.setattr(ProcessRegistry, "_background_max_runtime_seconds",
                        staticmethod(lambda: limit[0]))
    # The env builder reads the project's payload manifest through the home-I/O guard,
    # which refuses that read in this sandbox; the kill path under test does not need it.
    import os
    monkeypatch.setattr(ProcessRegistry, "_spawn_env",
                        staticmethod(lambda env_vars: {**os.environ, "PYTHONUNBUFFERED": "1"}))
    # "; true" keeps bash as a live wrapper: a bare "sleep 300" is exec'd in place (no child).
    session = registry.spawn_local("sleep 300; true", cwd="/tmp")
    try:
        wrapper = psutil.Process(session.process.pid)
        deadline = time.time() + 5
        children = []
        while time.time() < deadline and not children:
            children = wrapper.children(recursive=True)
            time.sleep(0.05)
        assert children, "expected the sleep child under the wrapper shell"
        child_pids = [c.pid for c in children]

        limit[0] = 1.0
        killed = registry._enforce_max_runtime(session.started_at + 5)

        assert session.id in killed
        assert not psutil.pid_exists(wrapper.pid) or wrapper.status() == psutil.STATUS_ZOMBIE
        for pid in child_pids:
            assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
        assert session.exited
        assert session.termination_source == "max_runtime"
    finally:
        registry.kill_process(session.id)
