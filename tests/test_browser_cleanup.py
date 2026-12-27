"""Lifecycle regressions for a node serving one RunID across multiple deliveries."""

import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from Framework import MainDriverApi as main
from Framework.Built_In_Automation.Sequential_Actions import (
    sequential_actions as actions,
)
from Framework.Built_In_Automation.Web.Playwright import BuiltInFunctions as pw
from Framework.Utilities import browser_processes as processes


@pytest.fixture
def node(monkeypatch):
    monkeypatch.setattr(
        main.shared, "shared_variables", {"dependency": {"Browser": "ChromeHeadless"}}
    )
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as selenium

    monkeypatch.setattr(main, "_retained_run_id", None)
    monkeypatch.setattr(processes, "_owned", set())
    monkeypatch.setattr(processes, "_roots", set())
    monkeypatch.setattr(selenium, "selenium_details", {})
    monkeypatch.setattr(selenium, "selenium_driver", None)
    monkeypatch.setattr(selenium, "current_driver_id", None)
    monkeypatch.setattr(selenium, "vdisplay", None)
    monkeypatch.setattr(selenium, "_parallel_sessions", {})
    monkeypatch.setattr(actions.node_health, "_workers", [])
    monkeypatch.setattr(processes, "journey_cleanup_failed", threading.Event())
    monkeypatch.setattr(main.CommonUtil, "load_testing", False)
    monkeypatch.setattr(main.CommonUtil, "ExecLog", lambda *a, **kw: None)
    monkeypatch.setattr(main.CommonUtil, "all_threads", {})
    monkeypatch.setattr(main.CommonUtil, "debug_status", False)
    monkeypatch.setattr(main.CommonUtil, "run_cancel", "")
    monkeypatch.setattr(main.CommonUtil, "global_var", {})
    monkeypatch.setattr(main.CommonUtil, "screen_capture_driver", None)
    worker = actions._ActionTimeoutWorker()
    monkeypatch.setattr(actions, "_action_worker", worker)
    yield selenium
    worker.retire()
    worker.thread.join(2)


def test_cleanup_on_owner_without_shared_page_and_after_one_session_fails(node):
    calls = []

    def record(name):
        calls.append((name, threading.get_ident()))
        if name in ("listener", "context1", "bridge1"):
            raise RuntimeError(name)

    def setup():
        pw._browser_state._playwright = SimpleNamespace(stop=lambda: record("stop"))
        for i in (1, 2):
            pw._browser_state.playwright_details[str(i)] = {
                "network_listeners": [
                    (
                        SimpleNamespace(remove_listener=lambda *_: record("listener")),
                        "",
                        None,
                    )
                ],
                "selenium_bridge": SimpleNamespace(
                    quit=lambda i=i: record(f"bridge{i}")
                ),
                "context": SimpleNamespace(close=lambda i=i: record(f"context{i}")),
                "browser": SimpleNamespace(close=lambda i=i: record(f"browser{i}")),
            }

    worker = actions._action_worker
    worker.run(setup, (), 2)
    main.shared.shared_variables.clear()
    with pytest.raises(main.BrowserCleanupError):
        main.cleanup_driver_instances()
    assert [name for name, _ in calls] == [
        "listener",
        "bridge1",
        "context1",
        "browser1",
        "listener",
        "bridge2",
        "context2",
        "browser2",
        "stop",
    ]
    assert all(
        tid == worker.thread.ident
        for name, tid in calls
        if not name.startswith("bridge")
    )
    main.cleanup_driver_instances()
    assert len(calls) == 9


def test_selenium_quit_failure_does_not_skip_next_driver_display_or_verification(
    node, monkeypatch
):
    calls = []

    def fail():
        calls.append("failed")
        raise RuntimeError("driver crashed")

    node.selenium_details.update(
        a={"driver": SimpleNamespace(quit=fail)},
        b={"driver": SimpleNamespace(quit=lambda: calls.append("quit"))},
    )
    node.vdisplay = SimpleNamespace(proc=None, stop=lambda: calls.append("display"))
    monkeypatch.setattr(
        processes, "stop_remaining", lambda: calls.append("verified") or True
    )
    with pytest.raises(main.BrowserCleanupError):
        main.cleanup_driver_instances()
    assert calls == ["failed", "quit", "display", "verified"]
    assert not node.selenium_details and node.vdisplay is None


def test_partial_launch_closes_browser_and_transport(node, monkeypatch):
    calls = []

    def fail(**kwargs):
        raise RuntimeError("context failed")

    browser = SimpleNamespace(new_context=fail, close=lambda: calls.append("close"))
    manager = SimpleNamespace(
        firefox=SimpleNamespace(launch=lambda **kw: browser),
        stop=lambda: calls.append("stop"),
    )
    monkeypatch.setattr(pw._browser_state, "_playwright", manager)
    monkeypatch.setattr(pw._browser_state, "playwright_details", {})
    main.shared.shared_variables["dependency"] = {"Browser": "Firefox"}
    with pytest.raises(RuntimeError, match="context failed"):
        pw._launch([])
    assert calls == ["close", "stop"]
    assert not pw._browser_state.playwright_details


def test_timeout_queues_cleanup_on_original_worker(node):
    release = threading.Event()
    closed = threading.Event()

    def hung_action():
        pw._browser_state.playwright_details["one"] = {
            "browser": SimpleNamespace(close=closed.set)
        }
        release.wait(3)

    worker = actions._action_worker
    try:
        with pytest.raises(TimeoutError):
            worker.run(hung_action, (), 0.05)
        assert not actions.close_playwright_sessions(timeout=0.05)
    finally:
        release.set()
    assert closed.wait(2)


def test_survivor_cleanup_is_scoped_to_registered_tree(node):
    # The sibling is also our child and uses the identical executable.
    cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
    with subprocess.Popen(cmd) as owned, subprocess.Popen(cmd) as sibling:
        try:
            processes.track(owned)
            assert processes.stop_remaining()
            assert owned.wait(timeout=1) is not None
            assert sibling.poll() is None
        finally:
            for child in (owned, sibling):
                if child.poll() is None:
                    child.kill()


@pytest.fixture
def deployment(node, monkeypatch, tmp_path):
    events = []
    common = main.CommonUtil
    monkeypatch.setattr(
        common, "MachineInfo", lambda: SimpleNamespace(getLocalUser=lambda: "node")
    )
    monkeypatch.setattr(common, "clear_all_logs", lambda: None)
    monkeypatch.setattr(common, "debug_code_error", lambda *a: None)
    monkeypatch.setattr(common, "tc_nums", {})
    monkeypatch.setattr(common, "all_logs_json", [])
    monkeypatch.setattr(
        common, "CreateJsonReport", lambda setInfo: events.append(setInfo["status"])
    )
    monkeypatch.setattr(main.ConfigModule, "remote_config", {})
    monkeypatch.setattr(
        main.ConfigModule,
        "get_config_value",
        lambda _, key, *a: str(tmp_path) if key == "temp_run_file_path" else "False",
    )
    monkeypatch.setattr(main.ConfigModule, "add_config_value", lambda *a: None)
    monkeypatch.setattr(main, "GlobalAttachment", dict)
    monkeypatch.setattr(main, "download_attachments", lambda *a: None)
    monkeypatch.setattr(
        main, "set_device_info_according_to_user_order", lambda *a, **kw: None
    )
    monkeypatch.setattr(main, "post_runid_cleanup", lambda: None)
    monkeypatch.setattr(main, "run_test_case", lambda *a: events.append("test"))
    monkeypatch.setattr(
        main, "upload_reports_and_zips", lambda *a: events.append("upload")
    )
    stop_remaining = processes.stop_remaining

    def verify():
        events.append("verified")
        return stop_remaining()

    monkeypatch.setattr(processes, "stop_remaining", verify)

    def deliver(case, mode=False, selection=("TEST-1", "TEST-2"), run_id="run"):
        return main.main(
            {},
            [
                {
                    "run_id": run_id,
                    "debug_clean": "NO",
                    "debug_steps": [],
                    "server_version": "8",
                    "device_info": None,
                    "team_id": 1,
                    "project_id": 1,
                    "dependency_list": {"Browser": "ChromeHeadless"},
                    "runtime_settings": dict(
                        threading=False,
                        local_run=False,
                        take_screenshot=False,
                        upload_log_file_only_for_fail=True,
                        window_size_x=0,
                        window_size_y=0,
                    ),
                    "run_time": {
                        "zeuz_auto_teardown": {"name": "mode", "value": str(mode)}
                    },
                    **(
                        {"deploy_test_cases": selection}
                        if selection is not None
                        else {}
                    ),
                    "test_cases": [
                        {
                            "testcase_no": case,
                            "title": "case",
                            "automatability": "Automated",
                        }
                    ],
                }
            ],
        )

    return events, deliver


@pytest.mark.parametrize("mode", [False, "on_run_end"])
def test_login_survives_only_intermediate_delivery(deployment, mode):
    events, deliver = deployment
    assert deliver("TEST-1", mode) == "pass"
    assert events == ["test", "In-Progress", "upload"]
    assert deliver("TEST-2", mode) == "pass"
    assert events[3:] == ["test", "verified", "Complete", "upload"]
    main.finish_browser_run()
    assert events.count("verified") == 1


def test_disabled_console_logging_survives_multiple_cases_in_one_delivery(deployment, monkeypatch):
    _, deliver = deployment
    enabled = []
    original = main.main

    def multi(devices, payload):
        info = payload[0]
        info["run_time"]["zeuz_collect_browser_log"] = {"name": "logs", "value": "False"}
        info["test_cases"].append(dict(info["test_cases"][0], testcase_no="TEST-2"))
        return original(devices, payload)

    def case(*args):
        enabled.append(actions._console_enabled())
        main.shared.Clean_Up_Shared_Variables("run")

    monkeypatch.setattr(main, "main", multi)
    monkeypatch.setattr(main, "run_test_case", case)
    assert deliver("TEST-1", False) == "pass"
    assert enabled == [False, False]


def test_unverified_cleanup_blocks_report(deployment, monkeypatch):
    events, deliver = deployment
    monkeypatch.setattr(processes, "stop_remaining", lambda: False)
    with pytest.raises(main.BrowserCleanupError):
        deliver("TEST-2")
    assert events == ["test"]


def test_exception_before_last_case_still_cleans_up(deployment, monkeypatch):
    events, deliver = deployment

    def fail(*args):
        raise RuntimeError("aborted")

    monkeypatch.setattr(main, "run_test_case", fail)
    assert deliver("TEST-1") is None
    assert events == ["verified"]


def test_cancellation_before_last_case_cleans_up(deployment, monkeypatch):
    events, deliver = deployment
    monkeypatch.setattr(
        main,
        "run_test_case",
        lambda *a: setattr(main.CommonUtil, "run_cancel", "Cancelled"),
    )
    assert deliver("TEST-1") == "pass"
    assert events == ["verified", "Cancelled", "upload"]


def test_orphaned_browser_is_still_verified_after_driver_exits(node):
    # Snapshot a grandchild while its parent is alive. It may be reparented
    # before the final verification, when it is no longer in our child tree.
    script = """
import subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
print(child.pid, flush=True)
sys.stdin.readline()
"""
    with subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as service:
        processes.track(service)
        child_pid = int(service.stdout.readline())
        child = next(p for p in processes.snapshot() if p.pid == child_pid)
        service.stdin.close()
        service.wait(timeout=3)
        assert child.is_running()
        assert processes.stop_remaining()
        assert not processes._live({child})


def test_memory_sampling_is_opt_in(node, monkeypatch):
    calls = []
    monkeypatch.setattr(processes, "log_memory", lambda *args: calls.append(args))
    monkeypatch.setattr(main, "_retained_run_id", "run")
    monkeypatch.setattr(main.CommonUtil, "current_tc_no", "case")
    main._sample_browser_memory("test_end")
    main.shared.shared_variables["zeuz_browser_memory"] = "off"
    main._sample_browser_memory("test_end")
    assert not calls
    main.shared.shared_variables["zeuz_browser_memory"] = "True"
    main._sample_browser_memory("test_end")
    assert calls == [("run", "case", "test_end")]


def test_memory_samples_hide_process_arguments(node, monkeypatch):
    import json

    samples = []
    monkeypatch.setattr(
        main.CommonUtil, "ExecLog", lambda _, message, level: samples.append(message)
    )
    with subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)", "sensitive-arg"]
    ) as child:
        try:
            processes.track(child)
            processes.log_memory("run", "case", "test_end")
            assert "sensitive-arg" not in samples[0]
            rows = json.loads(samples[0].removeprefix("BROWSER_MEMORY "))["processes"]
            assert {row["pid"] for row in rows} == {child.pid, processes.os.getpid()}
            assert all("rss_mib" in row for row in rows)
        finally:
            child.kill()


def test_replacement_driver_and_borrowed_context(node):
    calls = []
    node.selenium_driver = SimpleNamespace(quit=lambda: calls.append("old"))
    node._register_driver("web")
    node.selenium_driver = SimpleNamespace(quit=lambda: calls.append("new"))
    node._register_driver("web")
    assert calls == ["old"]
    main.cleanup_driver_instances()
    assert calls == ["old", "new"]
    assert pw._close_session(
        {
            "browser": SimpleNamespace(close=lambda: calls.append("disconnect")),
            "context": SimpleNamespace(close=lambda: calls.append("borrowed")),
            "borrowed_context": True,
        }
    )
    assert calls == ["old", "new", "disconnect"]


def test_parallel_playwright_journeys_close_on_their_own_threads(node, monkeypatch):
    barrier = threading.Barrier(15)
    closed = {}

    def journey(index):
        owner = threading.get_ident()
        pw._browser_state.playwright_details["web"] = {
            "browser": SimpleNamespace(
                close=lambda: closed.update({index: threading.get_ident()})
            )
        }
        barrier.wait(timeout=5)
        return owner

    monkeypatch.setattr(actions, "Run_Sequential_Actions", journey)
    with ThreadPoolExecutor(max_workers=15) as pool:
        owners = list(pool.map(actions._run_performance_journey, range(15)))
    assert len(set(owners)) == 15
    assert closed == dict(enumerate(owners))


@pytest.mark.parametrize("selection", [None, []])
def test_missing_selection_waits_for_done(deployment, monkeypatch, selection):
    events, deliver = deployment
    page = object()

    def test_case(*args):
        if events:
            assert main.shared.Get_Shared_Variables("playwright_page") is page
            assert (
                main.shared.Get_Shared_Variables("zeuz_browser_driver") == "playwright"
            )
        main.shared.shared_variables.update(
            playwright_page=page, zeuz_browser_driver="playwright"
        )
        main.shared.Clean_Up_Shared_Variables("run")
        events.append("test")

    monkeypatch.setattr(main, "run_test_case", test_case)
    for case in ("TEST-1", "TEST-2"):
        assert deliver(case, selection=selection) == "pass"
    assert events == ["test", "In-Progress", "upload"] * 2
    assert main._retained_run_id == "run"
    main.finish_browser_run()
    assert events[-1] == "verified"
    assert not main.shared.Test_Shared_Variables("playwright_page")


def test_action_timeout_exception_does_not_interrupt_browser_or_retire_worker(
    node, monkeypatch
):
    interrupted = []
    worker = actions._action_worker
    monkeypatch.setattr(processes, "interrupt_browser", interrupted.append)

    def inner_timeout(_):
        processes.using_browser("retained")
        raise TimeoutError("application timeout")

    assert actions._run_action_with_timeout(inner_timeout, []) == "zeuz_failed"
    assert interrupted == []
    assert actions._action_worker is worker
    assert not actions.node_health.stuck_threads()


def test_deadline_interrupts_only_the_browser_used_by_that_action(node, monkeypatch):
    release = threading.Event()
    interrupted = []

    def hang(_):
        processes.using_browser("target")
        release.wait(5)

    hang._zeuz_thread_affine = True
    monkeypatch.setattr(actions, "_get_action_timeout", lambda: 0.1)
    monkeypatch.setattr(processes, "interrupt_browser", interrupted.append)
    try:
        assert actions._run_action_with_timeout(hang, []) == "zeuz_failed"
        assert interrupted == ["target"]
    finally:
        release.set()


@pytest.mark.parametrize("constructed", [True, False])
def test_late_launch_cannot_outlive_completion(
    deployment, node, monkeypatch, constructed
):
    events, deliver = deployment
    release = threading.Event()
    calls = []
    worker = actions._action_worker
    monkeypatch.setattr(actions, "_get_action_timeout", lambda: 0.1)
    monkeypatch.setattr(main.CommonUtil, "Exception_Handler", lambda *_: "zeuz_failed")

    def options(*args):
        if not constructed:
            release.wait(5)
        return SimpleNamespace()

    def create(**kwargs):
        calls.append("created")
        release.wait(5)
        return SimpleNamespace(quit=lambda: calls.append("quit"))

    def launch(_):
        return node.Open_Browser("chrome", {"chrome": {}})

    monkeypatch.setattr(node, "generate_options", options)
    monkeypatch.setattr(node.webdriver, "Chrome", create)
    monkeypatch.setattr(
        main,
        "run_test_case",
        lambda *a: events.append(actions._run_action_with_timeout(launch, [])),
    )
    try:
        with pytest.raises(main.BrowserCleanupError, match="workers still active"):
            deliver("TEST-2")
        assert events == ["zeuz_failed", "verified"]
        assert main._retained_run_id == "run"
    finally:
        release.set()
        worker.thread.join(2)
    assert calls == (["created", "quit"] if constructed else [])
    assert not node.selenium_details and not actions.node_health.stuck_threads()
    main.finish_browser_run()


def test_parallel_selenium_same_id_and_shared_display(node, monkeypatch):
    monkeypatch.setattr(main.CommonUtil, "load_testing", True)
    barrier = threading.Barrier(2)
    closed = []
    node.vdisplay = SimpleNamespace(proc=None, stop=lambda: closed.append("display"))

    def run(index):
        driver = SimpleNamespace(quit=lambda: closed.append(index))
        node._register_driver("default", driver=driver)
        main.shared.Set_Shared_Variables("selenium_driver", driver)
        barrier.wait(timeout=5)
        assert node.get_driver() is driver
        assert main.shared.Get_Shared_Variables("selenium_driver") is driver
        assert main.shared.Shared_Variable_Export()["selenium_driver"] is driver
        code = f"worker_{index} = id(selenium_driver)"
        assert (
            actions.common.execute_python_code(
                [("execute python code", "action", code)]
            )
            == "passed"
        )
        assert main.shared.Get_Shared_Variables(f"worker_{index}") == id(driver)
        barrier.wait(timeout=5)
        if index == 0:
            assert node.Tear_Down_Selenium() == "passed"
        barrier.wait(timeout=5)
        if index == 1:
            assert closed == [0] and node.get_driver() is driver
            assert node.Tear_Down_Selenium() == "passed"

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(run, range(2)))
    assert closed == [0, 1]
    assert not node._parallel_sessions
    main.cleanup_driver_instances()
    assert closed == [0, 1, "display"]


@pytest.mark.parametrize("hang", [False, True])
def test_journey_failed_or_hung_close_is_reported(deployment, monkeypatch, hang):
    release = threading.Event()
    owners = []

    def close():
        owners.append(threading.get_ident())
        if hang:
            release.wait(5)
        else:
            raise RuntimeError("browser crashed")

    def journey(_):
        owners.append(threading.get_ident())
        pw._browser_state.playwright_details["web"] = {
            "browser": SimpleNamespace(close=close)
        }
        return "passed", []

    monkeypatch.setattr(actions, "Run_Sequential_Actions", journey)
    monkeypatch.setattr(actions, "_JOURNEY_CLOSE_TIMEOUT", 0.1)
    batch = actions._PerformanceBatch()
    try:
        assert batch([]) == ("zeuz_failed", [])
        assert batch.failed_cleanup.is_set()
        assert len(owners) == 2 and owners[0] == owners[1]
        assert bool(actions.node_health.stuck_threads()) == hang
    finally:
        batch.end()
        threads = actions.node_health.stuck_threads()
        release.set()
        for thread in threads:
            thread.join(2)
    assert not actions.node_health.stuck_threads()
    events, deliver = deployment
    with pytest.raises(main.BrowserCleanupError, match="performance journey teardown"):
        deliver("TEST-2")
    assert events == ["test", "verified"]


def test_expired_performance_batch_rejects_queued_and_late_launches(node, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    batch = actions._PerformanceBatch()

    def journey(_):
        entered.set()
        release.wait(5)
        with pytest.raises(RuntimeError, match="cancelled"):
            processes.check_launch()
        return "zeuz_failed", []

    monkeypatch.setattr(actions, "Run_Sequential_Actions", journey)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(batch, [])
        try:
            assert entered.wait(2)
            batch.end()
            assert actions.node_health.stuck_threads()
            assert batch([]) == ("zeuz_failed", [])
        finally:
            release.set()
        assert future.result(timeout=2) == ("zeuz_failed", [])


@pytest.fixture
def chrome(node, monkeypatch, tmp_path):
    """Run offline with a matching Chrome for Testing and ChromeDriver pair."""
    binary = os.environ.get("CHROME_BIN") or shutil.which("google-chrome")
    driver = shutil.which("chromedriver")
    if not binary or not driver:
        pytest.skip("Set CHROME_BIN and put the matching chromedriver on PATH")
    monkeypatch.setattr(
        node.ChromeForTesting, "setup_chrome_for_testing", lambda *_: (binary, driver)
    )

    def options(*args):
        opts = node.webdriver.ChromeOptions()
        opts.add_argument("--headless")
        return opts

    monkeypatch.setattr(node, "generate_options", options)
    main.shared.shared_variables.update(
        zeuz_auto_teardown=False, zeuz_browser_driver="playwright"
    )
    recovery = processes.browser_recovery
    monkeypatch.setattr(recovery, "_guard", None)
    monkeypatch.setattr(recovery, "_manifest", None)
    recovery.start(tmp_path / "browser-owners")
    try:
        yield {"chrome": {"binary_location": binary, "driver_path": driver}}
    finally:
        try:
            main.cleanup_driver_instances()
            if os.name == "posix":
                assert recovery.guard_pid() is None
                assert not recovery._manifest.exists()
        finally:
            if recovery._guard:
                recovery._guard.stdin.close()
                recovery._guard.wait(timeout=5)


@pytest.mark.parametrize("backend", ["selenium", "playwright"])
def test_real_parallel_browser_survives_failed_sibling(
    chrome, node, monkeypatch, backend
):
    barrier = threading.Barrier(2)
    first_cleaned = threading.Event()
    owned = {}

    def journey(index):
        title = f"worker-{index}"
        if backend == "selenium":
            assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
            driver = node.get_driver()
            driver.get(f"data:text/html,<title>{title}</title>")
            driver.execute_script("console.error(arguments[0])", title)
        else:
            state = pw._launch([])
            state["page"].set_content(f"<title>{title}</title>")
            driver = state["selenium_bridge"]
            state["page"].evaluate("text => console.error(text)", title)
        actions.write_browser_logs()
        owned[index] = processes.track_driver(driver)
        with main.shared.python_variables() as scope:
            exec("def current_title(): return selenium_driver.title", scope)
        barrier.wait(timeout=15)
        with main.shared.python_variables() as scope:
            assert scope["current_title"]() == title
        assert (
            node.get_driver()
            is driver
            is main.shared.Get_Shared_Variables("selenium_driver")
        )
        assert driver.title == title
        records = driver.get_log("browser")
        assert any(title in row["message"] for row in records)
        assert all(f"worker-{1 - index}" not in row["message"] for row in records)
        if index == 0:
            raise RuntimeError("failed journey")
        assert first_cleaned.wait(15)
        assert not processes._live({owned[0]})
        assert driver.title == title
        if backend == "playwright":
            assert pw.get_page().title() == title
        return "passed", []

    monkeypatch.setattr(actions, "Run_Sequential_Actions", journey)
    with ThreadPoolExecutor(2) as pool:
        first, second = [
            pool.submit(actions._run_performance_journey, i) for i in range(2)
        ]
        try:
            with pytest.raises(RuntimeError, match="failed journey"):
                first.result(timeout=35)
        finally:
            first_cleaned.set()
        assert second.result(timeout=35) == ("passed", [])
    assert owned[0] != owned[1]
    assert not processes.snapshot()


def test_real_retained_login_and_targeted_timeout(deployment, chrome, monkeypatch):
    events, deliver = deployment
    saved = {}
    owned = set()

    def first(_):
        for name in ("a", "b"):
            state = pw._launch([("driver id", "optional parameter", name)])
            saved[name] = state
            state["page"].evaluate("name => console.error('retained-' + name)", name)
            state["context"].add_cookies(
                [{"name": "login", "value": name, "url": "https://example.test/"}]
            )
        actions.write_browser_logs()
        owned.update(processes.snapshot())
        return "passed"

    def inner(_):
        pw.get_page()
        raise TimeoutError("application timeout")

    def check(_):
        return [s["context"].cookies()[0]["value"] for s in saved.values()]

    def hang(_):
        pw.get_page().wait_for_timeout(30000)

    def survivor(_):
        active = pw._launch([("driver id", "optional parameter", "a")])
        assert not saved["b"]["browser"].is_connected()
        assert active is saved["a"]
        logs = active["selenium_bridge"].get_log("browser")
        assert any("retained-a" in row["message"] for row in logs)
        assert all("retained-b" not in row["message"] for row in logs)
        return active["context"].cookies()[0]["value"]

    for action in (first, check, hang, survivor):
        action._zeuz_thread_affine = True

    watcher = None

    def case(*args):
        if os.name == "posix" and saved:
            assert processes.browser_recovery.guard_pid() == watcher
        run = actions._run_action_with_timeout
        if not saved:
            events.append(run(first, []))
        else:
            assert main._auto_teardown_mode() == "off"
            assert (
                main.shared.Get_Shared_Variables("playwright_page")
                is saved["b"]["page"]
            )
            events.append(run(inner, []))
            events.append(run(check, []))
            main.shared.shared_variables["action_timeout"] = 0.2
            events.append(run(hang, []))
            main.shared.shared_variables["action_timeout"] = 30
            events.append(run(survivor, []))
        main.shared.Clean_Up_Shared_Variables("run")

    monkeypatch.setattr(main, "run_test_case", case)
    assert deliver("TEST-1", selection=None) == "pass"
    assert events == ["passed", "In-Progress", "upload"]
    assert owned and processes._live(owned)
    watcher = processes.browser_recovery.guard_pid()
    if os.name == "posix":
        assert watcher is not None
    assert deliver("TEST-2") == "pass"
    assert processes.browser_recovery.guard_pid() is None
    assert events[3:] == [
        "zeuz_failed",
        ["a", "b"],
        "zeuz_failed",
        "a",
        "verified",
        "Complete",
        "upload",
    ]
    assert not processes._live(owned)
    assert not actions.node_health.stuck_threads()


def test_real_selenium_deadline_spares_retained_sibling(chrome, node):
    for name in ("a", "b"):
        assert node.Open_Browser("ChromeHeadless", chrome, name) == "passed"
        node.get_driver().get(f"data:text/html,<title>{name}</title>")
        node.get_driver().execute_script("console.error(arguments[0])", "log-" + name)
    actions.write_browser_logs()
    interrupted = node.selenium_details["b"]
    streams = [d["logs"]._files["browser"] for d in node.selenium_details.values()]
    owned = processes.snapshot()

    def hang(_):
        node.get_driver().execute_async_script("setTimeout(arguments[0], 30000)")

    main.shared.shared_variables["action_timeout"] = 0.25
    assert actions._run_action_with_timeout(hang, []) == "zeuz_failed"
    assert node.selenium_details["a"]["driver"].title == "a"
    assert any(
        "log-a" in r["message"]
        for r in node.selenium_details["a"]["driver"].get_log("browser")
    )
    assert not processes._live({interrupted["process"]})
    assert "b" not in node.selenium_details and streams[1].closed
    main.shared.shared_variables["action_timeout"] = 10
    assert node.Go_To_Link([
        ("go to link", "selenium action", "data:text/html,<title>reopened</title>"),
    ]) == "passed"
    assert node.get_driver().title == "reopened"
    assert node.selenium_details["b"]["driver"] is not interrupted["driver"]
    assert node.selenium_details["a"]["driver"].title == "a"
    main.cleanup_driver_instances()
    assert all(stream.closed for stream in streams)
    assert owned and not processes._live(owned)
    assert not actions.node_health.stuck_threads()


def test_real_selenium_logs_across_retained_cases(
    deployment, chrome, node, monkeypatch
):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/html" if self.path == "/" else "application/json"
            )
            self.end_headers()
            self.wfile.write(b'{"value":42}')

    events, deliver = deployment
    main.shared.shared_variables["zeuz_browser_driver"] = "selenium"
    options = node.generate_options

    def with_performance(*args):
        opts = options(*args)
        opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})
        return opts

    monkeypatch.setattr(node, "generate_options", with_performance)
    saved = []
    owned = set()

    watcher = None

    def case(*args):
        if os.name == "posix" and saved:
            assert processes.browser_recovery.guard_pid() == watcher
        assert main._auto_teardown_mode() == "off"
        main.shared.shared_variables["zeuz_collect_browser_log"] = False
        if not saved:
            assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
            driver = node.get_driver()
            driver.get(f"http://127.0.0.1:{server.server_port}/")
            driver.add_cookie({"name": "login", "value": "retained"})
            driver.execute_script("console.error('first-case')")
            actions.write_browser_logs()
            assert (
                node.capture_network_log(
                    [("capture network log", "selenium action", "start")]
                )
                == "passed"
            )
            for i in range(3):
                driver.execute_script(
                    "return fetch('/api/'+arguments[0]).then(r=>r.text())", i
                )
                actions.write_browser_logs()
            assert not type(driver).get_log(driver, "browser")
            saved.append(driver)
            owned.update(processes.snapshot())
        else:
            driver = node.get_driver()
            assert driver is saved[0]
            assert driver.get_cookie("login")["value"] == "retained"
            assert (
                node.capture_network_log(
                    [
                        ("capture network log", "selenium action", "stop"),
                        ("include response body", "input parameter", "true"),
                        ("save", "input parameter", "captured"),
                    ]
                )
                == "passed"
            )
            rows = main.shared.shared_variables["captured"]
            assert [r["body"] for r in rows] == ['{"value":42}'] * 3
            assert (
                sum("first-case" in r["message"] for r in driver.get_log("browser"))
                == 1
            )
            assert driver.get_log("browser") == []
            events.append("reused")
        main.shared.Clean_Up_Shared_Variables("run")

    monkeypatch.setattr(main, "run_test_case", case)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            assert deliver("TEST-1", selection=None) == "pass"
            assert owned and processes._live(owned)
            watcher = processes.browser_recovery.guard_pid()
            if os.name == "posix":
                assert watcher is not None
            assert deliver("TEST-2") == "pass"
            assert processes.browser_recovery.guard_pid() is None
        finally:
            server.shutdown()
            thread.join()
    assert events[-4:] == ["reused", "verified", "Complete", "upload"]
    assert not processes._live(owned)


def test_real_selenium_long_screenshot_preserves_window(chrome, node, tmp_path):
    from PIL import Image

    assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
    driver = node.get_driver()
    driver.set_window_size(640, 700)
    driver.get(
        "data:text/html,<!doctype html><body style='margin:0;height:22000px;background:linear-gradient(red,blue)'>"
    )
    original = driver.get_window_size()
    path = tmp_path / "full.png"
    node.save_screenshot(driver, path)
    assert driver.get_window_size() == original
    with Image.open(path) as image:
        assert image.height <= 16384
        assert image.height * image.width <= 16_000_000
        assert image.getpixel((10, 10))[0] > 240
        assert image.getpixel((10, image.height - 10))[2] > 240


def test_screenshot_failure_restores_retained_window(node, monkeypatch):
    sizes = []

    def fail(*args):
        raise RuntimeError("capture failed")

    driver = SimpleNamespace(
        get_window_size=lambda: {"width": 800, "height": 600},
        execute_script=lambda _: [1200, 2400, 1],
        set_window_size=lambda *size: sizes.append(size),
        find_element=fail,
    )
    monkeypatch.setattr(node.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match="capture failed"):
        node.save_screenshot(driver, "unused.png")
    assert sizes == [(1200, 2400), (800, 600)]
    driver.execute_script = lambda _: [1200, 6000, 2]
    with pytest.raises(ValueError, match="safe image size"):
        node.save_screenshot(driver, "unused.png")
    assert len(sizes) == 2


def test_element_list_keeps_live_handles_without_serializing_them(node, monkeypatch):
    class Element:
        def __repr__(self):
            pytest.fail("serialized WebElement")

    handles = [Element(), Element()]
    monkeypatch.setattr(node.LocateElement, "Get_Element", lambda *a, **kw: handles)
    assert (
        node.save_web_elements_in_list(
            [
                ("target", "target parameter", 'tag="a"'),
                ("save web elements in list", "selenium action", "items"),
            ]
        )
        == "passed"
    )
    assert main.shared.shared_variables["items"] is handles


@pytest.mark.parametrize(
    "paired, expected", [("yes", [["a", "x"], ["b"]]), ("no", [["a", "b"]])]
)
def test_attribute_list_extracts_one_column_at_a_time(
    node, monkeypatch, paired, expected
):
    read = []

    class Element:
        def __init__(self, value):
            self.value = value

        @property
        def text(self):
            read.append(self.value)
            return self.value

    def locate(rows, parent, return_all_elements=False):
        if not return_all_elements:
            return object()
        if rows[0][-1] == "a":
            return [Element("a"), Element("b")]
        assert read == ["a", "b"]
        return [Element("x")]

    monkeypatch.setattr(node.LocateElement, "Get_Element", locate)
    assert (
        node.save_attribute_values_in_list(
            [
                ("attributes", "target parameter", 'tag="a",\nreturn="text"'),
                ("attributes", "target parameter", 'tag="span",\nreturn="text"'),
                ("paired", "optional parameter", paired),
                ("save attribute values in list", "selenium action", "items"),
            ]
        )
        == "passed"
    )
    assert main.shared.shared_variables["items"] == expected


@pytest.mark.parametrize("backend", ["selenium", "playwright"])
def test_saved_elements_are_private_to_real_journeys(chrome, node, monkeypatch, backend):
    from Framework.Built_In_Automation.Shared_Resources import LocateElement as loc

    saved = threading.Event()
    ready = threading.Barrier(2)
    tokens = {}

    def journey(index):
        if backend == "selenium":
            assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
            driver = node.get_driver()
            driver.get(f"data:text/html,<button>test{index}</button>")
        else:
            driver = pw._launch([])["page"]
            driver.set_content(f"<button>test{index}</button>")
        # Serialize the two saves so that this test isolates storage from lookup.
        if index:
            assert saved.wait(15)
        element = loc.Get_Element(
            [("css", "element parameter", "button"), ("saved_el", "save parameter", "yes")],
            driver, element_wait=2,
        )
        assert element != "zeuz_failed"
        main.shared.Set_Shared_Variables("bundle", {"nested": [element]}, print_variable=False)
        main.shared.Set_Shared_Variables(f"plain_{index}", [index], print_variable=False)
        tokens[index] = main.shared.parse_variable("saved_el")
        saved.set()
        ready.wait(timeout=15)
        assert main.CommonUtil.ZeuZ_map_code_decoder(tokens[index]) is element
        peer_token = tokens[1 - index]
        assert main.CommonUtil.ZeuZ_map_code_decoder(peer_token) == peer_token
        assert main.shared.Get_Shared_Variables("saved_el") is element
        assert main.shared.Get_Shared_Variables("bundle")["nested"][0] is element
        assert loc.Get_Element([("", "get parameter", "%|saved_el|%")], driver) is element
        return "passed", []

    monkeypatch.setattr(actions, "Run_Sequential_Actions", journey)
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(actions._run_performance_journey, [0, 1])) == [("passed", [])] * 2
    assert not {"saved_el", "bundle"}.intersection(main.shared.shared_variables)
    assert all(main.shared.shared_variables[f"plain_{i}"] == [i] for i in range(2))


def test_simultaneous_native_lookups_use_their_own_driver(chrome, node, monkeypatch):
    from Framework.Built_In_Automation.Shared_Resources import LocateElement as loc

    barrier = threading.Barrier(2)
    lookup = loc._get_xpath_or_css_element

    def overlap(*args, **kwargs):
        barrier.wait(timeout=15)
        return lookup(*args, **kwargs)

    def journey(index):
        assert node.Open_Browser("ChromeHeadless", chrome) == "passed"
        driver = node.get_driver()
        driver.get(f"data:text/html,<button>test{index}</button>")
        element = loc.Get_Element([("css", "element parameter", "button")], driver, element_wait=2)
        text = element.text
        barrier.wait(timeout=15)
        assert text == f"test{index}"
        return "passed", []

    monkeypatch.setattr(loc, "_get_xpath_or_css_element", overlap)
    monkeypatch.setattr(actions, "Run_Sequential_Actions", journey)
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(actions._run_performance_journey, [0, 1])) == [("passed", [])] * 2


def test_debug_login_stays_in_its_run(deployment, chrome, monkeypatch):
    _, deliver = deployment
    cookies = []

    def visit(_):
        context = pw._launch([])["context"]
        cookies.append([cookie["value"] for cookie in context.cookies()])
        if len(cookies) == 1:
            context.add_cookies([{"name": "login", "value": "debug", "url": "https://example.test/"}])
        return "passed"

    visit._zeuz_thread_affine = True
    monkeypatch.setattr(main, "run_test_case", lambda *args: actions._run_action_with_timeout(visit, []))
    assert deliver("TEST-1", run_id="debug-1") == "pass"
    main.finish_browser_run()
    assert deliver("TEST-2", run_id="debug-1") == "pass"
    assert deliver("TEST-2", run_id="other") == "pass"
    assert cookies == [[], ["debug"], []]


@pytest.mark.parametrize("backend", ["selenium", "playwright"])
def test_real_failed_session_replacement_requires_named_retry(chrome, node, backend):
    from Framework.Built_In_Automation.Web import browser_sessions

    rows = [("driver id", "optional parameter", "web")]

    def exercise(_):
        if backend == "selenium":
            assert node.Open_Browser("ChromeHeadless", chrome, "web") == "passed"
            driver = node.get_driver()
        else:
            driver = pw._launch(rows)["selenium_bridge"]
        service = processes.track_driver(driver)
        quit_driver = driver.quit

        def fail():
            raise RuntimeError("quit failed")

        driver.quit = fail
        try:
            if backend == "selenium":
                assert node.Open_Browser("ChromeHeadless", chrome, "web") == "zeuz_failed"
                assert node.pending_quits()["web"]["driver"] is driver
            else:
                assert browser_sessions.teardown(rows) == "zeuz_failed"
                with pytest.raises(RuntimeError, match="pending teardown"):
                    pw._launch(rows)
                with pytest.raises(RuntimeError, match="No active"):
                    pw.get_page()
            assert browser_sessions.switch_browser(rows) == "zeuz_failed"
        finally:
            driver.quit = quit_driver
        assert browser_sessions.teardown(rows) == "passed"
        assert not processes._live({service})
        return "passed"

    exercise._zeuz_thread_affine = True
    assert actions._run_action_with_timeout(exercise, []) == "passed"
