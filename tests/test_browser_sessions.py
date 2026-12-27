"""Browser lifecycle tests across ZeuZ test-case and backend changes."""

import threading
from unittest.mock import Mock

import pytest

from Framework.Built_In_Automation.Sequential_Actions import sequential_actions as sa
from Framework.Built_In_Automation.Web import browser_sessions as sessions
from Framework.Built_In_Automation.Web.Playwright import BuiltInFunctions as pw


@pytest.fixture
def browsers(monkeypatch):
    values = {"dependency": {"Browser": "ChromeHeadless"}, "zeuz_browser_driver": "selenium"}
    monkeypatch.setattr(sa.sr, "shared_variables", values)
    monkeypatch.setattr(sa.sr, "protected_variables", [])
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as se

    monkeypatch.setattr(se, "selenium_details", {})
    monkeypatch.setattr(se, "selenium_driver", None)
    monkeypatch.setattr(se, "current_driver_id", None)
    monkeypatch.setattr(se, "_stop_vdisplay", Mock())
    monkeypatch.setattr(pw, "_browser_state", pw._BrowserState())
    monkeypatch.setattr(sa, "_action_worker", None)
    monkeypatch.setattr(sa, "_get_action_timeout", lambda: 0)
    monkeypatch.setattr(sa, "load_testing", False)
    monkeypatch.setattr(sa.CommonUtil, "load_testing", False)
    monkeypatch.setattr(sa.CommonUtil, "TakeScreenShot", Mock())
    monkeypatch.setattr(sa.CommonUtil, "set_screenshot_vars", Mock())
    monkeypatch.setattr(sa.CommonUtil, "action_perf", [])
    monkeypatch.setattr(sa.CommonUtil, "ExecLog", Mock())
    monkeypatch.setattr(sa.common, "shared_variable_to_value", lambda rows: rows)
    yield se, values
    if sa._action_worker:
        sa._action_worker.retire()


def page():
    return dict(page=Mock(), browser=Mock(), context=Mock())


def target(key):
    return [("driver_id", "optional parameter", key)]


def test_selenium_teardown_after_playwright_case_reset(browsers):
    se, values = browsers
    state = page()
    state["selenium_bridge"] = bridge = Mock()
    closed = []
    state["browser"].close.side_effect = lambda: closed.append(threading.get_ident())

    def setup(_):
        pw._browser_state.playwright_details["web"] = state
        return threading.get_ident()

    setup._zeuz_thread_affine = True
    worker = sa._run_action_with_timeout(setup, [])
    assert worker != threading.get_ident()
    assert "playwright_page" not in values
    native = Mock()
    se.selenium_details["native"] = {"driver": native}
    action = ("tear down browser", "selenium action", "")
    assert sa.Action_Handler([action], action, False) == "passed"
    assert closed == [worker]
    bridge.quit.assert_called_once()
    native.quit.assert_called_once()
    assert not se.selenium_details
    assert values["zeuz_browser_backends"] == {}


def test_named_switch_and_close_resolve_live_owner(browsers):
    se, values = browsers
    native = Mock()
    se.selenium_details["native"] = {"driver": native}
    state = page()
    pw._browser_state.playwright_details["web"] = state
    values["zeuz_browser_backends"] = {"web": "selenium"}
    assert sessions.switch_browser(target("web")) == "passed"
    assert values["common_driver"] is state["page"]
    assert sessions.switch_browser(target("native")) == "passed"
    assert sessions.teardown(target("web")) == "passed"
    assert se.selenium_driver is values["common_driver"] is native
    assert values["zeuz_browser_backends"] == {"native": "selenium"}
    native.quit.assert_not_called()
    assert sessions.teardown(target("web")) == "zeuz_failed"


def test_same_id_requires_explicit_backend(browsers):
    se, values = browsers
    native = Mock()
    se.selenium_details["A"] = {"driver": native}
    state = page()
    pw._browser_state.playwright_details["A"] = state
    assert sessions.switch_browser(target("A")) == "zeuz_failed"
    assert sessions.teardown(target("A")) == "zeuz_failed"
    native.quit.assert_not_called()
    state["browser"].close.assert_not_called()
    rows = target("A") + [("browser driver", "optional parameter", "selenium")]
    assert sessions.teardown(rows) == "passed"
    native.quit.assert_called_once()
    assert values["common_driver"] is state["page"]
    assert values["zeuz_browser_backends"] == {"A": "playwright"}


def test_failed_close_does_not_skip_other_sessions(browsers):
    se, values = browsers
    native = Mock()
    native.quit.side_effect = RuntimeError("driver error")
    se.selenium_details["A"] = {"driver": native}
    first, second = page(), page()
    first["context"].close.side_effect = RuntimeError("context error")
    pw._browser_state.playwright_details.update(first=first, second=second)
    assert sessions.teardown([]) == "zeuz_failed"
    first["browser"].close.assert_called_once()
    second["browser"].close.assert_called_once()
    assert values["zeuz_browser_backends"] == {"A": "selenium"}
    native.quit.side_effect = None
    assert sessions.teardown([]) == "passed"
    assert sessions.teardown([]) == "passed"
    assert "common_driver" not in values


def test_run_end_cleanup_without_page_variable(browsers):
    from Framework import MainDriverApi

    _, values = browsers
    state = page()

    def open_browser(_):
        pw._browser_state.playwright_details["retained"] = state

    open_browser._zeuz_thread_affine = True
    sa._run_action_with_timeout(open_browser, [])
    assert "playwright_page" not in values
    MainDriverApi.cleanup_driver_instances()
    state["browser"].close.assert_called_once()


def test_scoped_teardown_leaves_other_backend_open(browsers):
    se, values = browsers
    native = Mock()
    se.selenium_details["A"] = {"driver": native}
    state = page()
    pw._browser_state.playwright_details["B"] = state
    assert sessions.teardown([("browser driver", "optional parameter", "playwright")]) == "passed"
    native.quit.assert_not_called()
    state["browser"].close.assert_called_once()
    assert values["common_driver"] is native


def test_journey_teardown_preserves_same_id_outside_journey(browsers):
    from Framework.Utilities import browser_processes

    se, _ = browsers
    outside, inside = Mock(), Mock()
    se.selenium_details["A"] = {"driver": outside}
    with browser_processes.action_scope(browser_processes.Action(), set()):
        se._session().selenium_details["A"] = {"driver": inside}
        assert sessions.switch_browser(target("A")) == "passed"
        assert se.get_driver() is inside
        assert sessions.teardown(target("A")) == "passed"
        inside.quit.assert_called_once()
    outside.quit.assert_not_called()
    assert se.selenium_details["A"]["driver"] is outside


def test_bridge_quit_failure_can_be_retried_without_switching_to_closed_page(browsers):
    _, values = browsers
    state = page()
    bridge = state["selenium_bridge"] = Mock()
    bridge.quit.side_effect = [RuntimeError("quit failed"), None]
    pw._browser_state.current_driver_id = "web"
    pw._browser_state.playwright_details["web"] = state
    assert sessions.teardown(target("web")) == "zeuz_failed"
    state["browser"].close.assert_called_once()
    state["context"].new_cdp_session.assert_not_called()
    assert "common_driver" not in values
    with pytest.raises(RuntimeError, match="No active"):
        pw.get_page()
    with pytest.raises(RuntimeError, match="pending teardown"):
        pw._launch(target("web"))
    state["page"].title.assert_not_called()
    assert sessions.teardown(target("web")) == "passed"
    assert bridge.quit.call_count == 2
    assert not pw._browser_state.playwright_details


def test_failed_quit_is_retry_only_even_with_healthy_sibling(browsers):
    se, values = browsers
    bad, healthy = Mock(), Mock()
    bad.quit.side_effect = [RuntimeError("disconnected"), None]
    se.selenium_details.update(A={"driver": bad}, B={"driver": healthy})
    se.current_driver_id, se.selenium_driver = "A", bad
    assert sessions.teardown(target("A")) == "zeuz_failed"
    assert se.get_driver() is values["common_driver"] is healthy
    assert sessions.switch_browser(target("A")) == "zeuz_failed"
    assert se.Switch_Browser(target("A")) == "zeuz_failed"
    assert sessions.teardown(target("A")) == "passed"
    assert bad.quit.call_count == 2 and not se.pending_quits()
    assert se.get_driver() is healthy
    healthy.quit.assert_not_called()


def test_parallel_saved_functions_stay_with_their_browser(browsers):
    from concurrent.futures import ThreadPoolExecutor
    from Framework.Utilities import browser_processes as bp

    _, shared = browsers
    barrier = threading.Barrier(2)

    def journey(index):
        with bp.action_scope(bp.Action(), set()):
            original, replacement = object(), object()
            sa.sr.Set_Shared_Variables("selenium_driver", original)
            with sa.sr.python_variables() as scope:
                exec("def current_browser(): return selenium_driver\n"
                     "retained = [selenium_driver]", scope)
                scope[f"result_{index}"] = {"index": index}
            barrier.wait(timeout=5)
            assert "current_browser" not in shared and "retained" not in shared
            assert shared[f"result_{1-index}"] == {"index": 1-index}
            sa.sr.Set_Shared_Variables("selenium_driver", replacement)
            with sa.sr.python_variables() as scope:
                assert scope["current_browser"]() is replacement
                assert scope["retained"][0] is original
            sa.sr.clear_journey_variables()
            assert not scope

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(journey, range(2)))


@pytest.mark.parametrize("bridge", [True, False])
def test_failed_switch_preserves_active_playwright_session(browsers, monkeypatch, bridge):
    _, values = browsers
    good, bad = page(), page()
    pw._browser_state.playwright_details.update(good=good, bad=bad)
    assert sessions.switch_browser(target("good")) == "passed"
    if bridge:
        bad["selenium_bridge"] = Mock()
        bad["selenium_bridge"].switch_to.window.side_effect = RuntimeError("lost target")
    else:
        bad["page"].title.side_effect = RuntimeError("page closed")
    monkeypatch.setattr(sa.CommonUtil, "Exception_Handler", lambda *_: "zeuz_failed")
    assert sessions.switch_browser(target("bad")) == "zeuz_failed"
    assert pw._browser_state.current_driver_id == "good"
    assert pw.get_page() is values["playwright_page"] is values["common_driver"] is good["page"]


def test_in_place_python_aliases_cannot_escape_a_journey(browsers):
    from concurrent.futures import ThreadPoolExecutor
    from Framework.Utilities import browser_processes as bp

    _, shared = browsers
    shared.update(bucket={"nested": ([],)}, plain=[])
    barrier = threading.Barrier(2)

    def journey(i):
        with bp.action_scope(bp.Action(), set()):
            driver = object()
            sa.sr.Set_Shared_Variables("selenium_driver", driver)
            try:
                with sa.sr.python_variables() as scope:
                    if not i:
                        exec("bucket['nested'][0].append(selenium_driver)\nplain.append(1)", scope)
                    barrier.wait(timeout=5)
                    assert not shared["bucket"]["nested"][0]
                barrier.wait(timeout=5)
                with sa.sr.python_variables() as scope:
                    assert scope["bucket"]["nested"][0] == ([] if i else [driver])
                    assert scope["plain"] == [1]
            finally:
                sa.sr.clear_journey_variables()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(journey, range(2)))
    assert shared["bucket"] == {"nested": ([],)}


def test_parallel_python_shares_results_without_copying_unused_data(browsers):
    from concurrent.futures import ThreadPoolExecutor
    from Framework.Utilities import browser_processes as bp

    class Unused(list):
        def __iter__(self):
            pytest.fail("unused input traversed")

    _, shared = browsers
    shared.update(results=["existing"], entries={"existing": True}, unused=Unused(range(25000)))
    ready = threading.Barrier(15)

    def journey(i):
        with bp.action_scope(bp.Action(), set()):
            try:
                with sa.sr.python_variables() as scope:
                    scope["results"].append(i)
                    scope["entries"][i] = True
                    ready.wait(timeout=10)
            finally:
                sa.sr.clear_journey_variables()

    with ThreadPoolExecutor(15) as pool:
        list(pool.map(journey, range(15)))
    assert shared["results"][0] == "existing"
    assert sorted(shared["results"][1:]) == list(range(15))
    assert shared["entries"] == dict.fromkeys(["existing", *range(15)], True)


def test_python_defaultdict_cannot_publish_nested_driver(browsers):
    from collections import defaultdict
    from Framework.Utilities import browser_processes as bp

    _, shared = browsers
    shared["buckets"] = defaultdict(list)
    with bp.action_scope(bp.Action(), set()):
        try:
            driver = object()
            sa.sr.Set_Shared_Variables("selenium_driver", driver)
            with sa.sr.python_variables() as scope:
                exec("buckets['x'].append(selenium_driver)", scope)
                assert not shared["buckets"]
            with sa.sr.python_variables() as scope:
                assert scope["buckets"]["x"] == [driver]
        finally:
            sa.sr.clear_journey_variables()
    assert not shared["buckets"]


@pytest.mark.parametrize("action", ["switch browser", "tear down browser", "teardown"])
def test_lifecycle_routing_defers_unresolved_ids(browsers, action, monkeypatch):
    lookup = Mock(side_effect=AssertionError("premature ownership lookup"))
    monkeypatch.setattr(sa.sr, "Get_Shared_Variables", lookup)
    assert sa._route_playwright_action(action, "selenium action", target("%|id|%")) == "selenium action"
    lookup.assert_not_called()


@pytest.mark.parametrize("expression", [
    "globals().get('bucket')", "globals().setdefault('bucket', [])",
    "globals().copy()['bucket']", "dict(globals())['bucket']",
    "next(v for k, v in globals().items() if k == 'bucket')",
])
def test_python_mapping_access_isolates_nested_handles(browsers, expression):
    from Framework.Utilities import browser_processes as bp

    _, shared = browsers
    shared["bucket"] = []
    with bp.action_scope(bp.Action(), set()):
        try:
            sa.sr.Set_Shared_Variables("selenium_driver", object())
            with sa.sr.python_variables() as scope:
                exec(f"{expression}.append(selenium_driver)", scope)
                assert not shared["bucket"]
        finally:
            sa.sr.clear_journey_variables()
    assert not shared["bucket"]


def test_disconnected_playwright_cannot_overwrite_failed_cleanup(browsers):
    from playwright.sync_api import Error

    _, shared = browsers
    state = page()
    state["page"].title.side_effect = Error("disconnected")
    state["browser"].is_connected.return_value = False
    state["browser"].close.side_effect = [Error("failed close"), None]
    pw._browser_state.playwright_details["web"] = state
    pw._browser_state.current_driver_id = "web"
    shared["playwright_page"] = state["page"]
    with pytest.raises(RuntimeError, match="Failed to close previous"):
        pw._launch(target("web"))
    assert "playwright_page" not in shared
    assert pw._browser_state.playwright_details["web"] is state
    assert sessions.teardown(target("web")) == "passed"
    assert state["browser"].close.call_count == 2
