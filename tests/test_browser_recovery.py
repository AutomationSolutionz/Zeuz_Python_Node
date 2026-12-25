"""Offline POSIX crash tests. No server, account or installed recovery service required."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import psutil
import pytest

from Framework.Utilities import browser_processes as processes
from Framework.Utilities import browser_recovery as recovery

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX watchdog")


def wait_for(condition, timeout=15):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting for browser recovery"
        time.sleep(0.05)


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "_manifest", None)
    monkeypatch.setattr(recovery, "_DUMPS", tmp_path / "dumps")
    directory = tmp_path / "owners"
    recovery.start(directory)
    return directory


def test_startup_only_recovers_dead_owners_and_exact_process_identities(registry):
    cmd = [sys.executable, "-c", "import time;time.sleep(60)"]
    with subprocess.Popen(cmd) as orphan, subprocess.Popen(cmd) as live:
        try:
            owner = recovery._identity(psutil.Process())
            sibling = recovery._identity(psutil.Process(live.pid))
            old = registry / "owner-old.json"
            active = registry / "owner-live.json"
            active.write_text(json.dumps(dict(owner=owner, members=[sibling])))
            old.write_text(
                json.dumps(
                    dict(
                        owner=[owner[0], owner[1] - 1],
                        members=[
                            recovery._identity(psutil.Process(orphan.pid)),
                            [live.pid, sibling[1] - 1],
                        ],
                    )
                )
            )
            recovery.start(registry)
            assert not old.exists() and active.exists()
            assert orphan.wait(timeout=3) != 0
            assert live.poll() is None
            report = json.loads(
                next(recovery._DUMPS.glob("recovery_*.json")).read_text()
            )
            assert report["survivors"] == []
            assert str(orphan.pid) in report["at_recovery"]["browser_rss_bytes"]
        finally:
            orphan.kill()
            live.kill()


def test_retry_surviving_browser_and_keep_invalid_records_safe(registry, monkeypatch):
    record = registry / "owner-old.json"
    record.write_text(json.dumps(dict(owner=[99999999, 0], members=[])))
    monkeypatch.setattr(recovery, "stop", lambda _: {psutil.Process()})
    assert not recovery._recover(record)
    assert record.exists()
    record.write_text("truncated")
    assert not recovery._recover(record)
    assert record.exists()


@pytest.mark.parametrize("outcome", ["verified", "survivor", "blocked"])
def test_restart_requires_verified_exit(monkeypatch, outcome):
    release = threading.Event()
    monkeypatch.setattr(processes, "_restarting", threading.Event())

    def stop():
        if outcome == "blocked":
            release.wait(5)
        return outcome != "survivor"

    monkeypatch.setattr(processes, "stop_remaining", stop)
    try:
        assert processes.prepare_restart(0.2) == (outcome == "verified")
        with pytest.raises(RuntimeError, match="restart"):
            processes.check_launch()
    finally:
        release.set()


def test_restart_rechecks_after_late_registration(monkeypatch):
    monkeypatch.setattr(processes, "_restarting", threading.Event())
    checks = iter([True, False])
    monkeypatch.setattr(processes, "stop_remaining", lambda: next(checks))
    called = threading.Event()
    assert not processes.prepare_restart(stop_children=called.set)
    assert called.is_set()


def test_resource_snapshot_without_arguments(monkeypatch):
    monkeypatch.setattr(recovery, "_manifest", None)
    stats = recovery.sample([psutil.Process()])
    assert stats["available_bytes"] > 0
    assert len(stats["load_average"]) == 3
    assert stats["browser_rss_bytes"][os.getpid()] > 0
    if Path("/proc/pressure/memory").exists():
        assert "avg10" in stats["memory_pressure"]
    assert sys.executable not in json.dumps(stats)


# Each subprocess represents an independent Node. The two owners share one
# startup registry, but have their own display, driver and Chrome tree.
BROWSER_NODE = r"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path
from selenium import webdriver
from Framework.Utilities import browser_processes as processes, browser_recovery as recovery
from Framework.Utilities import node_watchdog

folder, backend, binary, driver_bin = sys.argv[1:]
folder = Path(folder)
recovery._DUMPS = folder
recovery.start(folder.parent / "owners")
if sys.platform.startswith("linux") and shutil.which("Xvfb"):
    display = subprocess.Popen(["Xvfb", "-displayfd", "1", "-nolisten", "tcp"], stdout=subprocess.PIPE)
    processes.track(display, shared=True)
    os.environ["DISPLAY"] = ":" + display.stdout.readline().decode().strip()
opts = webdriver.ChromeOptions()
opts.binary_location = binary
service = processes.ChromeService(executable_path=driver_bin)
if backend == "selenium":
    opts.add_argument("--headless")
    if os.getuid() == 0:
        opts.add_argument("--no-sandbox")
    driver = webdriver.Chrome(options=opts, service=service)
else:
    from playwright.sync_api import sync_playwright
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    pw = sync_playwright().start()
    transport = processes.playwright_transport(pw)
    assert transport is not None
    processes.track(transport)
    browser = pw.chromium.launch(executable_path=binary, env=recovery.browser_env(), args=[f"--remote-debugging-port={port}"])
    processes.track(transport, include_children=True)
    page = browser.new_page()
    opts.debugger_address = f"127.0.0.1:{port}"
    driver = webdriver.Chrome(options=opts, service=service)
late = (folder / "late").exists()
if not late:
    processes.track_driver(driver)
driver.get("data:text/html,<title>retained</title>")
driver.execute_script("window.retained = 741")
# Simulate a crash between ChromeDriver starting Chrome and the session
# constructor returning. Test-side observation must not publish to the registry.
if late:
    import psutil
    owned = set(psutil.Process().children(recursive=True)) - {psutil.Process(recovery.guard_pid())}
else:
    owned = processes.snapshot()
if (folder / "disable_guard").exists():
    recovery._guard.kill()
    recovery._guard.wait(timeout=5)
(folder / "processes").write_text(json.dumps([recovery._identity(p) for p in owned]))
(folder / "processes").rename(folder / "ready")
while not (folder / "go").exists():
    time.sleep(0.05)
assert driver.title == "retained"
assert driver.execute_script("return window.retained") == 741
if backend == "playwright":
    assert page.title() == "retained"
if late:
    service.process.kill()
    service.process.wait(3)
    os._exit(1)
if (folder / "restart").exists():
    assert processes.prepare_restart()
    assert not processes._live(owned)
    os._exit(0)
if (folder / "freeze").exists():
    node_watchdog.DUMP_DIR = folder
    node_watchdog.INTERPRETER_FROZEN_SECONDS = 1
    node_watchdog._arm_backstop()
    time.sleep(20)
    raise AssertionError("native watchdog failed to exit")
driver.quit()
if backend == "playwright":
    browser.close()
    pw.stop()
if "display" in globals():
    display.terminate()
    display.wait(timeout=3)
assert processes.stop_remaining()
"""


@pytest.mark.parametrize(
    "victim,mode",
    [
        ("selenium", "kill"),
        ("selenium", "late"),
        ("playwright", "freeze" if sys.platform.startswith("linux") else "kill"),
        ("selenium", "startup"),
        ("playwright", "restart"),
    ],
)
def test_real_crash_spares_parallel_retained_browser(
    tmp_path, victim, mode, monkeypatch
):
    binary = os.environ.get("CHROME_BIN") or shutil.which("google-chrome")
    driver = shutil.which("chromedriver")
    if not binary or not driver:
        pytest.skip("Set CHROME_BIN and put matching chromedriver on PATH")
    pytest.importorskip("playwright")
    nodes, owned = {}, {}
    sibling = "selenium" if victim == "playwright" else "playwright"
    try:
        for backend in (victim, sibling):
            folder = tmp_path / backend
            folder.mkdir()
            if backend == victim and mode == "startup":
                (folder / "disable_guard").touch()
            if backend == victim and mode == "late":
                (folder / "late").touch()
                (folder / "disable_guard").touch()
            node = nodes[backend] = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    BROWSER_NODE,
                    str(folder),
                    backend,
                    binary,
                    driver,
                ]
            )
            ready = folder / "ready"
            wait_for(lambda: ready.exists() or node.poll() is not None, timeout=35)
            assert node.poll() is None
            owned[backend] = {
                recovery._resolve(i) for i in json.loads(ready.read_text())
            } - {None}
            assert any("chromedriver" in p.name().lower() for p in owned[backend])
            if sys.platform.startswith("linux") and shutil.which("Xvfb"):
                assert any(p.name() == "Xvfb" for p in owned[backend])
        assert owned[victim].isdisjoint(owned[sibling])
        dead = nodes[victim]
        if mode == "late":
            (tmp_path / victim / "go").touch()
            assert dead.wait(timeout=10) == 1
            monkeypatch.setattr(recovery, "_manifest", None)
            monkeypatch.setattr(recovery, "_DUMPS", tmp_path / victim)
            assert any(
                "chrom" in p.name().lower() for p in processes._live(owned[victim])
            )
            recovery.start(tmp_path / "owners")
        elif mode == "restart":
            (tmp_path / victim / "restart").touch()
            (tmp_path / victim / "go").touch()
            assert dead.wait(timeout=20) == 0
        elif mode == "freeze":
            (tmp_path / victim / "freeze").touch()
            (tmp_path / victim / "go").touch()
            assert dead.wait(timeout=10) == 1
            assert (
                "Timeout (0:00:01)"
                in (tmp_path / victim / "interpreter_frozen.txt").read_text()
            )
        else:
            dead.kill()
            dead.wait(timeout=5)
            if mode == "startup":
                monkeypatch.setattr(recovery, "_manifest", None)
                monkeypatch.setattr(recovery, "_DUMPS", tmp_path / victim)
                assert processes._live(owned[victim])
                recovery.start(tmp_path / "owners")
        wait_for(lambda: not processes._live(owned[victim]))
        wait_for(
            lambda: not list((tmp_path / "owners").glob(f"owner-{dead.pid}-*.json"))
        )
        if mode != "restart":
            wait_for(lambda: list((tmp_path / victim).glob("recovery_*.json")))
            report = json.loads(
                next((tmp_path / victim).glob("recovery_*.json")).read_text()
            )
            assert report["survivors"] == []
            assert report["at_recovery"]["available_bytes"] > 0
            assert report["owner"][0] == dead.pid
        assert nodes[sibling].poll() is None
        (tmp_path / sibling / "go").touch()
        assert nodes[sibling].wait(timeout=25) == 0
        assert not processes._live(owned[sibling])
        assert not list((tmp_path / "owners").glob("owner-*.json"))
    finally:
        for node in nodes.values():
            if node.poll() is None:
                node.kill()
                node.wait()
        for members in owned.values():
            recovery.stop(processes._live(members))


def test_transport_discovery_supports_both_layouts_and_unknown_versions():
    from types import SimpleNamespace as Obj

    transport = Obj(_proc=Obj(pid=321))
    old = Obj(_impl_obj=Obj(_connection=Obj(_transport=transport)))
    new = Obj(stop=Obj(__self__=Obj(_client=Obj(_transport=transport))))
    assert processes.playwright_transport(old) is transport._proc
    assert processes.playwright_transport(new) is transport._proc
    assert processes.playwright_transport(Obj(_impl_obj=Obj(_connection=Obj()))) is None


def test_restart_barrier_waits_for_launch_registration(monkeypatch):
    restarting = threading.Event()
    monkeypatch.setattr(processes, "_restarting", restarting)
    checked = []
    monkeypatch.setattr(
        processes, "stop_remaining", lambda: checked.append("verified") or True
    )
    result = []
    with processes.launch():
        thread = threading.Thread(
            target=lambda: result.append(processes.prepare_restart(3))
        )
        thread.start()
        assert restarting.wait(2)
        with pytest.raises(RuntimeError, match="restart"):
            with processes.launch():
                pytest.fail("a new launch crossed the restart barrier")
        checked.append("registered")
    thread.join(5)
    assert result == [True] and checked == ["registered", "verified"]


def test_execve_recovers_previous_generation_with_same_pid(tmp_path):
    # A new interpreter must not mistake its own prior incarnation for a live sibling.
    script = """
from Framework.Utilities import browser_recovery as recovery
from pathlib import Path
import os, sys, subprocess, psutil
folder = Path(sys.argv[1])
recovery._DUMPS = folder / 'reports'
recovery.start(folder / 'owners')
if len(sys.argv) == 2:
    child = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(20)'])
    recovery.publish({psutil.Process(child.pid)})
    print(os.getpid(), child.pid, flush=True)
    os.execv(sys.executable, [sys.executable, '-c', (folder/'run.py').read_text(), str(folder), 'after'])
print(os.getpid(), flush=True)
"""
    (tmp_path / "run.py").write_text(script)
    proc = subprocess.Popen(
        [sys.executable, "-c", script, str(tmp_path)], stdout=subprocess.PIPE, text=True
    )
    before, pid = map(int, proc.stdout.readline().split())
    child = psutil.Process(pid)
    try:
        assert int(proc.stdout.readline()) == before
        assert proc.wait(timeout=8) == 0
        assert not recovery.live({child})
        assert not list((tmp_path / "owners").glob("owner-*.json"))
    finally:
        recovery.stop({child})
        proc.kill()
        proc.wait()


def test_watcher_remembers_detached_child_of_exited_service(registry, monkeypatch):
    monkeypatch.setattr(recovery, "_guard", None)
    service = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import sys, subprocess, time
sys.stdin.readline()
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(25)'])
print(child.pid, flush=True)
time.sleep(25)
""",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    child = None
    try:
        recovery.publish({psutil.Process(service.pid)})
        service.stdin.write("launch\n")
        service.stdin.flush()
        child = psutil.Process(int(service.stdout.readline()))
        observed = recovery._manifest.with_suffix(".observed")
        wait_for(
            lambda: observed.exists()
            and recovery._identity(child) in json.loads(observed.read_text())
        )
        service.kill()
        service.wait(timeout=3)
        assert child in recovery.remaining_members()
        assert not recovery.stop(recovery.remaining_members())
        assert not recovery.live({child})
    finally:
        service.kill()
        service.wait()
        if child:
            recovery.stop({child})
        recovery.publish(set())
        if recovery._guard:
            recovery._guard.stdin.close()
            recovery._guard.wait(timeout=5)
