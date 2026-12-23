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
    pw._browser_state.playwright_details["web"] = state
    assert sessions.teardown(target("web")) == "zeuz_failed"
    state["browser"].close.assert_called_once()
    state["context"].new_cdp_session.assert_not_called()
    assert "common_driver" not in values
    assert sessions.teardown(target("web")) == "passed"
    assert bridge.quit.call_count == 2
    assert not pw._browser_state.playwright_details
