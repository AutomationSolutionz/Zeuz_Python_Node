"""Regressions for parallel execution, session reuse and interrupted cleanup."""

import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from Framework.Built_In_Automation.Sequential_Actions import (
    common_functions as common,
    sequential_actions as sa,
)
from Framework.Built_In_Automation.Web import driver_logs as dl
from Framework.Built_In_Automation.Web.Playwright import BuiltInFunctions as pw
from Framework.Utilities import browser_processes as bp
from tests import test_browser_cleanup
from tests.test_driver_logs import Driver

chrome = test_browser_cleanup.chrome
node = test_browser_cleanup.node
sr = common.sr


def test_parallel_python_actions_preserve_shared_containers(monkeypatch):
    d = dict(
        plain=[],
        cols={},
        nested={"rows": []},
        groups={"items": {}},
        s=set(),
        ready=threading.Barrier(15),
    )
    monkeypatch.setattr(sr, "shared_variables", d)
    monkeypatch.setattr(common.CommonUtil, "ExecLog", lambda *a, **kw: None)
    assert sr.Initialize_Dict([[("", "", "ordered")]]) == "passed"
    monkeypatch.setattr(common.CommonUtil, "load_testing", True)

    def one(i):
        code = f'plain.append({i}); cols[{i}]=1; ordered[{i}]=1; nested["rows"].append({i}); groups["items"][{i}]=1; s.add({i}); ready.wait(10)'
        return common.execute_python_code([("execute python code", "action", code)])

    with ThreadPoolExecutor(15) as pool:
        results = list(pool.map(one, range(15)))
    assert results.count("passed") == 15
    for collection in (
        d["plain"],
        d["cols"],
        d["ordered"],
        d["nested"]["rows"],
        d["groups"]["items"],
        d["s"],
    ):
        assert sorted(collection) == list(range(15))


def test_python_and_framework_updates_both_survive(node):
    sr.shared_variables.update(seq=[], tbl={})
    with bp.action_scope(bp.Action(), set()):
        with sr.python_variables() as g:
            exec('seq.append("A"); tbl["A"]=1', g)
            assert sr.Append_List_Shared_Variables("seq", "B") == "passed"
            assert sr.Append_Dict_Shared_Variables("tbl", {"B": 2}) == "passed"
        sr.clear_journey_variables()
    assert (
        set(sr.shared_variables["seq"]) == set(sr.shared_variables["tbl"]) == {"A", "B"}
    )


def test_journey_containers_cannot_pass_live_drivers_to_siblings(
    chrome, node, monkeypatch
):
    sr.shared_variables.update(q=deque(), bucket=[], direct=[])
    ready = threading.Barrier(2)

    def journey(i):
        assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
        driver = node.get_driver()
        driver.get("data:text/html,<title>worker-%d</title>" % i)
        sr.Get_Shared_Variables("direct").append(driver)
        with sr.python_variables() as g:
            if not i:
                exec("q.append(selenium_driver)", g)
                sr.Get_Shared_Variables("bucket").append(driver)
            ready.wait(10)
            if i:
                assert not g["q"] and not sr.Get_Shared_Variables("bucket")
            ready.wait(10)
        return "passed", []

    monkeypatch.setattr(sa, "Run_Sequential_Actions", journey)
    with ThreadPoolExecutor(2) as pool:
        assert (
            list(pool.map(sa._run_performance_journey, [0, 1])) == [("passed", [])] * 2
        )
    assert not sr.shared_variables["direct"]
    assert not sr.shared_variables["q"] and not sr.shared_variables["bucket"]


def test_failed_playwright_launch_keeps_unclosed_bridge_for_retry(
    chrome, node, monkeypatch
):
    def work(_):
        def fail(driver_id):
            bridge = pw._browser_state.playwright_details[driver_id]["selenium_bridge"]
            patch.setattr(
                bridge, "quit", Mock(side_effect=RuntimeError("lost connection"))
            )
            raise RuntimeError("activation failed")

        with monkeypatch.context() as patch:
            patch.setattr(pw, "_set_active", fail)
            with pytest.raises(RuntimeError, match="activation failed"):
                pw._launch([])

        state = pw._browser_state.playwright_details["default"]
        assert state["retry_close"]
        with pytest.raises(RuntimeError, match="pending teardown"):
            pw._launch([])
        assert pw._close_sessions("default") == "passed"
        assert not pw._browser_state.playwright_details

    work._zeuz_thread_affine = True
    sa._run_action_with_timeout(work, [])


def test_console_recovers_after_one_disk_error(monkeypatch):
    d = Driver()
    logs = dl.DriverLogs(d, {})
    events = []
    real = dl.tempfile.TemporaryFile

    def broken():
        raise OSError("full")

    monkeypatch.setattr(dl.tempfile, "TemporaryFile", broken)
    d.emit("browser", "first")
    logs.flush(events.extend, print, force=True)
    monkeypatch.setattr(dl.tempfile, "TemporaryFile", real)
    for i in range(5):
        d.emit("browser", str(i))
        logs.flush(events.extend, print, force=True)
    raw = d.get_log("browser")
    logs.close(d)
    assert len(raw) == 6 and events == raw and not d.queues


def test_failed_native_browser_replacement_clears_active_aliases(
    chrome, node, monkeypatch
):
    assert node.Open_Browser("ChromeHeadless", chrome, "web") == "passed"
    d = node.get_driver()
    d.get("data:text/html,<title>pending</title>")
    node._publish_active_browser()
    original = d.quit
    d.quit = Mock(side_effect=RuntimeError("fail quit"))
    monkeypatch.setitem(
        sr.shared_variables, "dependency", {"Browser": "FirefoxHeadless"}
    )
    try:
        res = node.Go_To_Link([("driver id", "optional parameter", "web")])
        assert "web" in node.pending_quits() and res == "zeuz_failed"
        assert all(
            sr.shared_variables.get(k) is not d
            for k in ("selenium_driver", "common_driver")
        )
    finally:
        d.quit = original
        node._close_sessions("web")


def test_retained_playwright_owner_survives_legacy_load_loop(
    chrome, node, monkeypatch, tmp_path
):
    def task(_):
        st = pw._launch([])
        st["page"].set_content("<title>retained</title>")
        return st["page"].title()

    task._zeuz_thread_affine = True
    assert sa._run_action_with_timeout(task, []) == "retained"
    monkeypatch.setattr(sa, "load_testing", False)
    monkeypatch.setattr(sa.CommonUtil, "performance_report", {})
    monkeypatch.setattr(sa.ConfigModule, "get_config_value", lambda *a: str(tmp_path))
    calls = []

    def iteration(indices):
        calls.append((indices, bp.in_journey()))
        return "passed", []

    monkeypatch.setattr(sa, "Run_Sequential_Actions", iteration)
    row = ("2", "loop action", "2,3")
    result = sa.Loop_Action_Handler(
        [row, ("total thread", "optional parameter", "1")], row, 0
    )

    assert result[0] in sa.passed_tag_list
    assert calls == [([1, 2], True)] * 2
    assert not sa.load_testing and not sa.CommonUtil.load_testing

    def title(_):
        return pw.get_page().title()

    title._zeuz_thread_affine = True
    assert sa._run_action_with_timeout(title, []) == "retained"


def test_in_flight_console_read_routes_new_rows_to_current_case(monkeypatch):
    ready, go = threading.Event(), threading.Event()

    class Slow(Driver):
        def get_log(self, kind):
            ready.set()
            go.wait(3)
            return super().get_log(kind)

    d = Slow()
    logs = dl.DriverLogs(d, {})
    monkeypatch.setattr(bp, "log_timeout", lambda: 0.05)
    a, b = [], []
    logs.flush(a.extend, lambda *_: None, force=True)
    assert ready.is_set()
    d.emit("browser", "case_A")
    dl.begin_case()
    d.emit("browser", "case_B")
    d.queues["browser"][-1]["timestamp"] = dl.time.time_ns() // 1_000_000
    go.set()
    logs._poll.join(2)
    logs.flush(b.extend, lambda *_: None, force=True)
    raw = d.get_log("browser")
    logs.close(d)
    assert not a and b == raw[1:]
    assert [row["message"] for row in raw] == ["case_A", "case_B"]


def test_parent_driver_alias_is_hidden_from_journey(chrome, node, monkeypatch):
    assert node.Open_Browser("ChromeHeadless", chrome, "outside") == "passed"
    d = node.get_driver()
    d.get("data:text/html,<title>outside</title>")
    sr.Set_Shared_Variables("zeuz_saved_browser", d)
    sr.shared_variables["nested"] = {"handles": deque([d])}

    def journey(i):
        assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
        inner = node.get_driver()
        inner.get("data:text/html,<title>inside</title>")
        assert sr.Get_Shared_Variables("zeuz_saved_browser") is not d
        assert sr.Get_List_from_Shared_Variables("nested") == "zeuz_failed"
        exported = dict(sr.Shared_Variable_Export())
        assert "zeuz_saved_browser" not in exported and "nested" not in exported
        with sr.python_variables() as scope:
            assert scope.get("zeuz_saved_browser") is None
            assert scope["selenium_driver"] is inner
        return "passed", []

    monkeypatch.setattr(sa, "Run_Sequential_Actions", journey)
    assert sa._run_performance_journey([0]) == ("passed", [])
    assert sr.shared_variables["nested"]["handles"][0] is d
    assert d.title == "outside"


@pytest.mark.parametrize("reset_store", [True, False])
def test_cancelled_journey_cannot_publish_to_new_case(node, monkeypatch, reset_store):
    entered, go = threading.Event(), threading.Event()
    sr.shared_variables.update(responses=[], keep=True)

    def journey(i):
        with sr.python_variables() as g:
            exec("responses.append('old'); status='old'; del keep", g)
            entered.set()
            go.wait(5)
        return "passed", []

    monkeypatch.setattr(sa, "Run_Sequential_Actions", journey)
    batch = sa._PerformanceBatch()
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(batch, 1)
        assert entered.wait(3)
        batch.end()
        if reset_store:
            sr.Clean_Up_Shared_Variables("run")
        sr.shared_variables.update(responses=["new"], status="new", keep=True)
        go.set()
        future.result(5)
    bp.journey_cleanup_failed.clear()
    assert (
        sr.shared_variables["responses"] == ["new"]
        and sr.shared_variables["status"] == "new"
        and sr.shared_variables["keep"]
    )


@pytest.mark.parametrize("invalid", [False, True])
def test_legacy_loop_restores_mode_on_failure(node, monkeypatch, tmp_path, invalid):
    monkeypatch.setattr(sa.CommonUtil, "performance_report", {})
    monkeypatch.setattr(
        sa.ConfigModule, "get_config_value", lambda *args: str(tmp_path)
    )
    monkeypatch.setattr(sa, "Run_Sequential_Actions", lambda _: ("zeuz_failed", []))
    loop = ("2", "loop action", "2")
    result = sa.Loop_Action_Handler(
        [loop, ("total thread", "optional parameter", "11" if invalid else "1")],
        loop,
        0,
    )
    assert (result if invalid else result[0]) == "zeuz_failed"
    assert not sa.CommonUtil.load_testing and not sa.load_testing
