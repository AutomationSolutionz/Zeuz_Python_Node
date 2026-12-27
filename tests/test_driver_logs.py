"""Regression coverage for the two independent ChromeDriver log queues."""

import json
import threading
from types import SimpleNamespace

import pytest

from Framework.Built_In_Automation.Sequential_Actions import (
    sequential_actions as actions,
)
from Framework.Built_In_Automation.Web.Playwright import BuiltInFunctions as pw
from Framework.Built_In_Automation.Web import driver_logs


class Driver:
    def __init__(self):
        self.queues = {}
        self.reads = []

    def emit(self, kind, message):
        self.queues.setdefault(kind, []).append({"message": message, "timestamp": 123})

    def get_log(self, log_type):
        self.reads.append(log_type)
        return self.queues.pop(log_type, [])

    def quit(self):
        pass


def test_console_file_and_raw_bridge_reader_both_receive_the_message(
    monkeypatch, tmp_path
):
    state = bridge()
    driver = state["selenium_bridge"]
    monkeypatch.setattr(pw._browser_state, "playwright_details", {"main": state})
    monkeypatch.setattr(actions.sr, "shared_variables", {"selenium_driver": driver})
    monkeypatch.setattr(actions.CommonUtil, "show_browser_log", False)
    monkeypatch.setattr(actions.CommonUtil, "previous_log_line", "")
    monkeypatch.setattr(
        actions.CommonUtil, "temp_config", lambda: tmp_path / "test.conf"
    )
    monkeypatch.setattr(
        actions.ConfigModule,
        "get_config_value",
        lambda section, key, *args: str(tmp_path) if key == "log_folder" else "False",
    )
    try:
        driver.emit("browser", "console entry")
        driver.emit("performance", "network event")
        actions.write_browser_logs()
        actions.write_browser_logs()
        contents = (tmp_path / "BrowserLog.log").read_text()
        assert contents.count("console entry") == 1
        assert "network event" not in contents
        assert driver.get_log("browser")[0]["message"] == "console entry"
    finally:
        pw._close_selenium_bridge(state)


def bridge(key="goog:loggingPrefs", level="ALL"):
    driver = Driver()
    caps = {key: {"performance": level}} if level else {}
    return {
        "selenium_bridge": driver,
        "selenium_capabilities": caps,
        "bridge_logs": driver_logs.DriverLogs(driver, caps),
        "context": SimpleNamespace(pages=[]),
        "network": [],
        "capturing_network": False,
    }


@pytest.fixture
def session(monkeypatch):
    state = bridge()
    monkeypatch.setattr(pw._browser_state, "playwright_details", {"a": state})
    monkeypatch.setattr(pw._browser_state, "current_driver_id", "a")
    monkeypatch.setattr(
        actions.sr,
        "shared_variables",
        {
            "selenium_driver": state["selenium_bridge"],
            "zeuz_auto_teardown": False,
        },
    )
    output = []
    monkeypatch.setattr(
        actions.CommonUtil,
        "ExecLog",
        lambda module, msg, level, **kw: output.append((msg, level, kw)),
    )
    yield state, output
    pw._close_selenium_bridge(state)


@pytest.mark.parametrize("enabled", [True, False])
def test_console_reporting_does_not_consume_raw_reader_or_performance(session, enabled):
    state, output = session
    driver = state["selenium_bridge"]
    actions.sr.shared_variables["zeuz_collect_browser_log"] = enabled
    for label in ("first", "second"):
        driver.emit("browser", label)
        driver.emit("performance", label + "-network")
        actions.write_browser_logs()
        assert not driver.queues
    driver.emit("browser", "latest")
    assert [r["message"] for r in driver.get_log(log_type="browser")] == [
        "first",
        "second",
        "latest",
    ]
    assert driver.get_log("browser") == []
    assert [r["message"] for r in driver.get_log("performance")] == [
        "first-network",
        "second-network",
    ]
    assert driver.get_log("performance") == []
    assert [msg for msg, level, _ in output if level == 6] == (
        ["first", "second"] if enabled else []
    )
    assert all(
        kw["print_Execlog"] == actions.CommonUtil.show_browser_log
        for _, level, kw in output
        if level == 6
    )
    assert not state["bridge_logs"]._files


@pytest.mark.parametrize("level", [None, "OFF", "ALL"])
def test_background_edge_queue_and_throttling_are_per_session(session, level):
    first, _ = session
    other = bridge("ms:loggingPrefs", level)
    pw._browser_state.playwright_details["other"] = other
    try:
        for state, label in [(first, "a"), (other, "b")]:
            state["selenium_bridge"].emit("performance", label)
        pw.flush_bridge_logs(lambda _: None)
        pw.flush_bridge_logs(lambda _: None)
        driver = other["selenium_bridge"]
        assert not driver.reads
        assert first["selenium_bridge"].reads == ["browser", "performance"]
        actions.write_browser_logs()
        assert driver.reads == (
            ["browser", "performance"] if level == "ALL" else ["browser"]
        )
        assert first["selenium_bridge"].get_log("performance")[0]["message"] == "a"
        assert driver.get_log("performance")[0]["message"] == "b"
    finally:
        pw._close_selenium_bridge(other)


def test_capture_discards_only_performance_without_loading_history(
    session, monkeypatch
):
    state, _ = session
    driver = state["selenium_bridge"]
    for command in ("start", "stop"):
        driver.emit("browser", command)
        driver.emit("performance", "old")
        actions.write_browser_logs()
        stream = state["bridge_logs"]._files["performance"]
        driver.emit("performance", "waiting")
        with monkeypatch.context() as m:
            m.setattr(
                driver_logs.json,
                "loads",
                lambda *_: pytest.fail("reloaded discarded logs"),
            )
            assert (
                pw.capture_network_log([("capture network log", "action", command)])
                == "passed"
            )
        assert stream.closed
        assert driver.get_log("performance") == []
    assert [r["message"] for r in driver.get_log("browser")] == ["start", "stop"]


def test_storage_failure_preserves_batch_and_falls_back_to_raw_driver(
    session, monkeypatch
):
    state, output = session
    driver = state["selenium_bridge"]
    driver.emit("performance", "private event")

    def no_space():
        raise OSError("no space")

    monkeypatch.setattr(driver_logs.tempfile, "TemporaryFile", no_space)
    actions.write_browser_logs()
    driver.emit("performance", "new event")
    actions.write_browser_logs()
    assert driver.reads.count("performance") == 1
    assert [r["message"] for r in driver.get_log("performance")] == [
        "private event",
        "new event",
    ]
    assert any("OSError" in msg for msg, _, _ in output)
    assert "private event" not in str(output)


def test_close_releases_unread_files_even_when_quit_fails(session):
    state, _ = session
    driver = state["selenium_bridge"]
    driver.emit("browser", "unread")
    driver.emit("performance", "unread")
    actions.write_browser_logs()
    files = list(state["bridge_logs"]._files.values())

    def fail():
        raise RuntimeError("quit failed")

    driver.quit = fail
    with pytest.raises(RuntimeError):
        pw._close_selenium_bridge(state)
    assert len(files) == 2 and all(f.closed for f in files)


@pytest.mark.parametrize("fail", [True, False])
def test_step_finally_restores_selenium_console_collection(monkeypatch, fail):
    driver = Driver()
    driver.emit("browser", "warning")
    output = []
    monkeypatch.setattr(actions.sr, "shared_variables", {"selenium_driver": driver})
    monkeypatch.setattr(
        actions.CommonUtil,
        "ExecLog",
        lambda module, msg, level, **kw: output.append((msg, level)),
    )
    monkeypatch.setattr(actions.common, "unmask_step_data", lambda rows: rows)
    monkeypatch.setattr(
        actions.common, "adjust_element_parameters", lambda rows, _: rows
    )
    monkeypatch.setattr(actions.common, "verify_step_data", lambda rows: "passed")
    monkeypatch.setattr(actions.sr, "Set_Shared_Variables", lambda *args, **kw: None)
    monkeypatch.setattr(actions.sr, "test_action_info", [], raising=False)
    monkeypatch.setattr(actions, "_run_action_with_timeout", lambda fn, args: fn(args))

    def run(*args):
        if fail:
            raise ValueError("failed action")
        return "passed", []

    monkeypatch.setattr(actions, "Run_Sequential_Actions", run)
    if fail:
        with pytest.raises(ValueError, match="failed action"):
            actions.Sequential_Actions([], [])
    else:
        assert actions.Sequential_Actions([], []) == "passed"
    assert ("warning", 6) in output
    assert driver.reads == ["browser"]
    actions.sr.shared_variables["zeuz_collect_browser_log"] = "off"
    actions.write_browser_logs()
    assert driver.reads == ["browser"]


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setattr(
        actions.sr, "shared_variables", {"dependency": {"Browser": "ChromeHeadless"}}
    )
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as node

    monkeypatch.setattr(node, "selenium_details", {})
    monkeypatch.setattr(node, "current_driver_id", None)
    monkeypatch.setattr(node, "selenium_driver", None)
    monkeypatch.setattr(node.CommonUtil, "load_testing", False)
    output = []
    monkeypatch.setattr(
        node.CommonUtil,
        "ExecLog",
        lambda mod, msg, level=1, **kw: output.append((msg, level, kw)),
    )
    driver = Driver()
    node._register_driver(
        "first",
        driver=driver,
        log_capabilities={"goog:loggingPrefs": {"performance": "ALL"}},
    )
    actions.sr.shared_variables.update(selenium_driver=driver, zeuz_auto_teardown=False)
    try:
        yield node, driver, output
    finally:
        for detail in node.selenium_details.values():
            node._quit_driver(detail)


@pytest.mark.parametrize("enabled", [True, False])
def test_native_logs_survive_reuse_and_drain_inactive_drivers(native, enabled):
    node, first, output = native
    actions.sr.shared_variables["zeuz_collect_browser_log"] = enabled
    first.emit("browser", "one")
    actions.write_browser_logs(step_end=False)
    node._register_driver("first", driver=first)
    first.emit("browser", "two")
    first.emit("performance", "network")
    second = Driver()
    node._register_driver(
        "second",
        driver=second,
        log_capabilities={"ms:loggingPrefs": {"performance": "OFF"}},
    )
    actions.sr.shared_variables["selenium_driver"] = second
    second.emit("browser", "other")
    actions.write_browser_logs(step_end=False)
    actions.write_browser_logs(step_end=False)
    assert second.reads == ["browser"]
    assert first.queues
    actions.write_browser_logs()
    assert not first.queues and not second.queues
    assert first.get_log("performance")[0]["message"] == "network"
    assert [r["message"] for r in first.get_log("browser")] == ["one", "two"]
    assert first.get_log("browser") == []
    assert second.get_log("browser")[0]["message"] == "other"
    assert [m for m, level, _ in output if level == 6] == (
        ["one", "other", "two"] if enabled else []
    )


def test_native_failed_replacement_quit_releases_archives(native):
    node, driver, _ = native
    driver.emit("browser", "previous")
    actions.write_browser_logs()
    stream = node.selenium_details["first"]["logs"]._files["browser"]

    def fail():
        raise RuntimeError("quit failed")

    driver.quit = fail
    replacement = Driver()
    from unittest.mock import Mock
    replacement.quit = Mock()
    with pytest.raises(RuntimeError, match="previous driver"):
        node._register_driver("first", driver=replacement, log_capabilities={})
    assert stream.closed
    replacement.quit.assert_called_once()
    assert node.pending_quits()["first"]["driver"] is driver
    assert "first" not in node.selenium_details
    driver.quit = Mock()
    assert node._close_sessions("first") == "passed"
    driver.quit.assert_called_once()
    assert not node.pending_quits()


def test_close_does_not_wait_for_a_stuck_driver_read():
    entered, finish = threading.Event(), threading.Event()

    class SlowDriver(Driver):
        def get_log(self, kind):
            if kind == "performance":
                entered.set()
                finish.wait(5)
            return super().get_log(kind)

    driver = SlowDriver()
    logs = driver_logs.DriverLogs(driver, {})
    driver.emit("browser", "old")
    logs.drain("browser")
    stream = logs._files["browser"]
    driver.emit("performance", "late")
    reader = threading.Thread(target=logs.drain, args=("performance",))
    reader.start()
    closer = threading.Thread(target=logs.close, args=(driver,))
    try:
        assert entered.wait(2)
        closer.start()
        closer.join(1)
        assert not closer.is_alive() and stream.closed
    finally:
        finish.set()
        reader.join()
    assert not logs._files


@pytest.mark.parametrize("include_body", [True, False])
def test_native_capture_filters_archived_and_live_events(native, include_body):
    node, driver, output = native
    fetched = []

    def body(command, params):
        assert command == "Network.getResponseBody"
        fetched.append(params["requestId"])
        return {"body": "private payload"}

    driver.execute_cdp_cmd = body

    def emit(event, identifier, **params):
        message = {
            "method": "Network." + event,
            "params": dict(params, requestId=identifier),
        }
        driver.emit("performance", json.dumps({"message": message}))

    driver.emit("browser", "keep")
    driver.emit("performance", "obsolete")
    actions.write_browser_logs()
    old = node.selenium_details["first"]["logs"]._files["performance"]
    assert (
        node.capture_network_log([("capture network log", "action", "start")])
        == "passed"
    )
    assert old.closed
    for i in range(6):
        emit("requestWillBeSent", i, request={"method": "POST" if i == 2 else "GET"})
    actions.write_browser_logs()
    for i, url in enumerate(
        [
            "api.test/a",
            "api.test/x.js",
            "api.test/b",
            "other.test/a",
            "api.test/c",
            "api.test/d",
        ]
    ):
        emit(
            "responseReceived",
            i,
            type="Fetch",
            response={
                "url": "https://" + url,
                "mimeType": "application/json",
                "status": 404 if i == 4 else 201,
            },
        )
        if i == 1:
            actions.write_browser_logs()
    assert (
        node.capture_network_log(
            [
                ("capture network log", "action", "stop"),
                ("filter domain", "input parameter", "api.test"),
                ("include request method", "input parameter", "GET"),
                ("include status code", "input parameter", "200-202"),
                ("include response body", "input parameter", str(include_body)),
                ("save", "input parameter", "collected"),
            ]
        )
        == "passed"
    )
    rows = actions.sr.shared_variables["collected"]
    assert [r["url"] for r in rows] == ["https://api.test/a", "https://api.test/d"]
    assert [r.get("body") for r in rows] == [
        "private payload" if include_body else None
    ] * 2
    assert fetched == ([0, 5] if include_body else [])
    assert "private payload" not in str(output)
    assert driver.get_log("performance") == []
    assert driver.get_log("browser")[0]["message"] == "keep"


def test_native_stop_without_save_discards_without_parsing(native, monkeypatch):
    node, driver, _ = native
    driver.emit("performance", "archived")
    actions.write_browser_logs()
    stream = node.selenium_details["first"]["logs"]._files["performance"]
    driver.emit("performance", "live")
    with monkeypatch.context() as patch:
        patch.setattr(
            driver_logs.json, "loads", lambda *_: pytest.fail("parsed discarded entry")
        )
        assert (
            node.capture_network_log(
                [
                    ("capture network log", "action", "stop"),
                    ("include response body", "input parameter", "true"),
                ]
            )
            == "passed"
        )
    assert stream.closed and driver.get_log("performance") == []


def test_expired_action_cannot_drain_the_next_session(native):
    node, driver, _ = native
    processes = node.browser_processes
    action = processes.Action()
    root = object()
    node.selenium_details["first"]["process"] = root
    with processes.action_scope(action, None):
        processes.using_browser(root)
        actions.write_browser_logs()
        assert action.target is None
        action.cancelled.set()
        driver.emit("browser", "subsequent action")
        actions.write_browser_logs()
        assert driver.queues["browser"][0]["message"] == "subsequent action"


def test_stalled_bridge_diagnostics_cannot_interrupt_native_action(native, monkeypatch):
    node, driver, _ = native
    started, release = threading.Event(), threading.Event()
    interrupted = []
    targets = []
    worker = actions._ActionTimeoutWorker()
    monkeypatch.setattr(actions, "_action_worker", worker)
    monkeypatch.setattr(actions, "_get_action_timeout", lambda: 0.3)
    monkeypatch.setattr(actions, "_force_kill_hung_browser_sessions", interrupted.append)
    monkeypatch.setattr(actions, "load_testing", False)
    node.selenium_details["first"]["process"] = "native"

    class Slow(Driver):
        def get_log(self, kind):
            started.set()
            release.wait(3)
            return super().get_log(kind)

    bridge_driver = Slow()
    bridge_driver.emit("browser", "retained")
    logs = driver_logs.DriverLogs(bridge_driver, {})

    def run(_):
        pw._browser_state.playwright_details["B"] = {
            "process": "bridge", "bridge_logs": logs, "selenium_bridge": bridge_driver,
        }
        pw._browser_state.current_driver_id = "B"
        node.browser_processes.using_browser("native")
        pw.flush_bridge_logs(None)
        targets.append(node.browser_processes._local.action.target)
        return "passed"

    try:
        assert actions._run_action_with_timeout(run, []) == "passed"
        assert started.is_set() and targets == [None] and not interrupted
    finally:
        release.set()
        worker.retire()
        worker.thread.join(4)
        if logs._poll:
            logs._poll.join(4)
    assert bridge_driver.get_log("browser")[0]["message"] == "retained"
    logs.close(bridge_driver)


@pytest.mark.parametrize("enabled", [True, False])
def test_late_console_batch_is_reported_once_and_preserves_raw_read(monkeypatch, enabled):
    release = threading.Event()
    reports, warnings = [], []

    class Slow(Driver):
        def get_log(self, kind):
            assert release.wait(5)
            return super().get_log(kind)

    driver = Slow()
    logs = driver_logs.DriverLogs(driver, {})
    monkeypatch.setattr(driver_logs.browser_processes, "log_timeout", lambda: 0.05)
    try:
        driver.emit("browser", "late")
        logs.flush(reports.extend if enabled else None, lambda msg, _: warnings.append(msg), force=True)
        assert warnings and not reports
        release.set()
        logs._poll.join(3)
        driver.emit("browser", "next")
        logs.flush(reports.extend, pytest.fail, force=True)
        logs.flush(reports.extend, pytest.fail, force=True)
        expected = ["late", "next"] if enabled else ["next"]
        assert [r["message"] for r in reports] == expected
        assert [r["message"] for r in driver.get_log("browser")] == ["late", "next"]
        assert driver.get_log("browser") == []
    finally:
        release.set()
        logs.close(driver)


@pytest.mark.parametrize("backend", ["selenium", "playwright"])
def test_slow_console_reporting_never_interrupts_retained_sessions(native, monkeypatch, backend):
    node, driver, _ = native
    worker = actions._ActionTimeoutWorker()
    started, release = threading.Event(), threading.Event()
    interrupted = []
    monkeypatch.setattr(actions, "_action_worker", worker)
    monkeypatch.setattr(actions, "_get_action_timeout", lambda: 0.3)
    monkeypatch.setattr(actions, "_force_kill_hung_browser_sessions", interrupted.append)
    monkeypatch.setattr(actions, "load_testing", False)
    monkeypatch.setattr(actions.node_health, "_workers", [])
    node.selenium_details["first"]["process"] = "native"
    state = bridge()
    state["process"] = "retained"

    def slow_report(rows):
        started.set()
        release.wait(3)

    def run(_):
        pw._browser_state.playwright_details["B"] = state
        pw._browser_state.current_driver_id = "B"
        node.browser_processes.using_browser("native")
        actions.write_browser_logs()

    run._zeuz_thread_affine = True
    monkeypatch.setattr(actions, "_write_console", slow_report)
    emitter = driver if backend == "selenium" else state["selenium_bridge"]
    emitter.emit("browser", "test")
    try:
        assert actions._run_action_with_timeout(run, []) == "zeuz_failed"
        assert started.is_set() and not interrupted
        release.set()
        assert emitter.get_log("browser")[0]["message"] == "test"
    finally:
        release.set()
        worker.retire()
        worker.thread.join(4)
        pw._close_selenium_bridge(state)


@pytest.mark.parametrize("finish_before_boundary", [True, False])
def test_late_console_batch_does_not_cross_report_boundary(monkeypatch, finish_before_boundary):
    release = threading.Event()

    class Slow(Driver):
        def get_log(self, kind):
            assert release.wait(3)
            return super().get_log(kind)

    driver = Slow()
    logs = driver_logs.DriverLogs(driver, {})
    monkeypatch.setattr(driver_logs.browser_processes, "log_timeout", lambda: 0.05)
    output = []
    try:
        driver.emit("browser", "first")
        logs.flush(output.extend, lambda *_: None, force=True)
        assert not output
        if not finish_before_boundary:
            driver_logs.begin_case()
        release.set()
        logs._poll.join(3)
        if finish_before_boundary:
            driver_logs.begin_case()
        driver.emit("browser", "second")
        logs.flush(output.extend, pytest.fail, force=True)
        assert [r["message"] for r in output] == ["second"]
        assert [r["message"] for r in driver.get_log("browser")] == ["first", "second"]
    finally:
        release.set()
        logs.close(driver)


def test_teardown_does_not_wait_for_stalled_archive(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    driver = Driver()
    logs = driver_logs.DriverLogs(driver, {})
    driver.emit("browser", "before")
    logs.drain("browser")
    stream = logs._files["browser"]
    write = driver_logs.gzip.GzipFile.write

    def pause(*args):
        entered.set()
        release.wait(5)
        return write(*args)

    monkeypatch.setattr(driver_logs.gzip.GzipFile, "write", pause)
    driver.emit("browser", "late")
    reader = threading.Thread(target=logs.drain, args=("browser",))
    reader.start()
    try:
        assert entered.wait(2)
        closer = threading.Thread(target=logs.close, args=(driver,))
        closer.start()
        closer.join(1)
        assert not closer.is_alive()
    finally:
        release.set()
        reader.join(3)
    assert stream.closed and not logs._files


@pytest.mark.parametrize("change_case", [True, False])
def test_queued_poll_cannot_take_later_console_rows(monkeypatch, change_case):
    driver = Driver()
    logs = driver_logs.DriverLogs(driver, {})
    monkeypatch.setattr(driver_logs.browser_processes, "log_timeout", lambda: 0.05)
    early, late = [], []
    with logs._read_lock:
        logs.flush(early.extend, lambda *_: None, force=True)
        if change_case:
            driver_logs.begin_case()
        driver.emit("browser", "new")
    logs._poll.join(2)
    assert not driver.reads
    logs.flush(late.extend, lambda *_: None, force=True)
    assert not early and [row["message"] for row in late] == ["new"]
    assert driver.get_log("browser") == late
    logs.close(driver)
