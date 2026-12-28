"""Offline POSIX crash tests. No server, account or installed recovery service required."""

import json
import os
from pathlib import Path
import shutil
import signal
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
    monkeypatch.setattr(recovery, "_guard", None)
    monkeypatch.setattr(recovery, "_manifest", None)
    monkeypatch.setattr(recovery, "_DUMPS", tmp_path / "dumps")
    directory = tmp_path / "owners"
    recovery.start(directory)
    return directory


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux /proc scan")
def test_observer_shares_one_scan_and_excludes_unregistered_siblings(monkeypatch):
    script = """
import subprocess, sys
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
print(child.pid, flush=True)
sys.stdin.readline()
child.terminate()
child.wait(timeout=3)
"""
    workers = []
    scans = []
    children = psutil.Process.children

    def count(proc, recursive=False):
        scans.append(proc.pid)
        return children(proc, recursive=recursive)

    monkeypatch.setattr(psutil.Process, "children", count)
    try:
        for _ in range(3):
            workers.append(
                subprocess.Popen(
                    [sys.executable, "-c", script],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                )
            )
        roots = [psutil.Process(w.pid) for w in workers]
        nested = [psutil.Process(int(w.stdout.readline())) for w in workers]
        record = dict(
            owner=recovery._identity(psutil.Process()),
            members=[recovery._identity(p) for p in roots[:2]],
        )
        # A stale identity must not authorize the third tree.
        record["members"].append([roots[2].pid, roots[2].create_time() - 1])
        expected = set(roots[:2] + nested[:2])
        assert recovery._members(record, observer_parent=os.getpid()) == expected
        assert scans == [os.getpid()]
        # A missing root in the shared walk requires per-root discovery.
        scans.clear()
        monkeypatch.setattr(
            psutil.Process,
            "children",
            lambda p, recursive: [] if p.pid == os.getpid() else count(p, recursive),
        )
        assert recovery._members(record, observer_parent=os.getpid()) == expected
        assert set(scans) == {p.pid for p in roots[:2]}
    finally:
        for worker in workers:
            worker.communicate(input=b"quit\n", timeout=5)


@pytest.mark.parametrize("frozen", [False, True])
def test_retire_idle_watcher_and_rearm_next_run(registry, monkeypatch, frozen):
    monkeypatch.setattr(processes, "_owned", set())
    monkeypatch.setattr(processes, "_roots", set())
    previous = None
    for cycle in range(2):
        child = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
        try:
            root = processes.track(child)
            guard = recovery._guard
            assert guard.pid == recovery.guard_pid()
            assert not recovery.retire_idle_guard()  # manifest is still active
            assert root in processes.snapshot()
            assert guard is not previous
            previous = guard
            child.terminate()
            child.wait(timeout=3)
            # Simulate a fork retaining the writer. Closing stdin alone would
            # keep select blocked. A frozen helper also needs the bounded kill.
            writer = os.dup(guard.stdin.fileno())
            try:
                if frozen and not cycle:
                    os.kill(guard.pid, signal.SIGSTOP)
                assert processes.stop_remaining()
                assert guard.returncode == (
                    -signal.SIGKILL if frozen and not cycle else 0
                )
                assert recovery.guard_pid() is None
                assert not list(registry.glob("owner-*"))
            finally:
                os.close(writer)
        finally:
            child.kill()
            child.wait()
            if recovery._guard:
                recovery._guard.kill()
                recovery._guard.wait(timeout=3)


def test_retirement_waits_for_verified_empty_ownership(monkeypatch):
    monkeypatch.setattr(processes, "_owned", set())
    monkeypatch.setattr(processes, "_roots", set())
    monkeypatch.setattr(recovery, "_manifest", None)
    retired = []
    monkeypatch.setattr(
        recovery, "retire_idle_guard", lambda: retired.append(1) or True
    )
    with processes.launch():
        assert not processes.stop_remaining()
    # Registration or a survivor during the teardown must also prevent retirement.
    current = psutil.Process()
    monkeypatch.setattr(recovery, "stop", lambda *a, **kw: {current})
    assert not processes.stop_remaining()
    assert not retired
    monkeypatch.setattr(recovery, "stop", lambda *a, **kw: set())
    assert processes.stop_remaining()
    assert retired == [1]


@pytest.mark.parametrize("stage", ["early_scan", "retirement"])
def test_concurrent_launch_waits_for_idle_retirement(monkeypatch, stage):
    monkeypatch.setattr(processes, "_owned", set())
    monkeypatch.setattr(processes, "_roots", set())
    monkeypatch.setattr(recovery, "_manifest", None)
    retiring = threading.Event()
    release = threading.Event()
    attempting = threading.Event()
    launched = threading.Event()
    verified = []

    def retire():
        retiring.set()
        return release.wait(5)

    def launch():
        attempting.set()
        with processes.launch():
            launched.set()

    if stage == "early_scan":
        def scan():
            assert retire()
            return set()

        monkeypatch.setattr(recovery, "remaining_members", scan)
    else:
        monkeypatch.setattr(recovery, "retire_idle_guard", retire)
    cleanup = threading.Thread(
        target=lambda: verified.append(processes.stop_remaining())
    )
    worker = threading.Thread(target=launch)
    cleanup.start()
    try:
        assert retiring.wait(3)
        worker.start()
        assert attempting.wait(3)
        assert not launched.wait(0.1)
    finally:
        release.set()
        cleanup.join(3)
        if worker.ident is not None:
            worker.join(3)
    assert verified == [True] and launched.is_set()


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
# Exercise crash protection on a second run in the same interpreter.
prior = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
processes.track(prior)
prior.terminate()
prior.wait(timeout=3)
assert processes.stop_remaining()
assert recovery.guard_pid() is None
if sys.platform.startswith("linux") and shutil.which("Xvfb"):
    display = processes.Xvfb(1280, 720, 24)
    display.start()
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
    time.sleep(1.5)
    assert page.title() == "retained"
    assert driver.execute_script("return window.retained") == 741
    (folder / "still_running").touch()
    time.sleep(30)  # Parent will kill us to exercise actual crash recovery.
driver.quit()
if backend == "playwright":
    browser.close()
    pw.stop()
if "display" in globals():
    display.stop()
assert processes.stop_remaining()
assert recovery.guard_pid() is None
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
            wait_for(lambda: (tmp_path / victim / "still_running").exists() or dead.poll() is not None)
            assert dead.poll() is None
            dead.kill()
            assert dead.wait(timeout=10) == -signal.SIGKILL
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


@pytest.mark.parametrize("replace_guard", [False, True])
def test_watcher_remembers_detached_child_of_exited_service(registry, monkeypatch, replace_guard):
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
    child = replacement = None
    try:
        monkeypatch.setattr(processes, "_roots", set())
        monkeypatch.setattr(processes, "_owned", set())
        monkeypatch.setattr(processes, "_restarting", threading.Event())
        processes.track(service)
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
        # Run cleanup takes this snapshot before calling stop_remaining.
        assert not processes.snapshot()
        assert child in recovery.remaining_members()
        if replace_guard:
            recovery._guard.kill()
            recovery._guard.wait(timeout=3)
            replacement = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(25)"])
            new_root = processes.track(replacement)
            wait_for(lambda: recovery._identity(new_root) in json.loads(observed.read_text()))
            assert child in recovery.remaining_members()
        processes._restarting.set()  # No framework logging during recovery.
        assert processes.stop_remaining()
        assert not recovery.live({child}) and recovery.guard_pid() is None
        assert not list(registry.glob("owner-*"))
    finally:
        service.kill()
        service.wait()
        if replacement:
            replacement.kill()
            replacement.wait()
        if child:
            recovery.stop({child})
        recovery.publish(set())
        if recovery._guard:
            recovery._guard.stdin.close()
            recovery._guard.wait(timeout=5)


def test_late_tagged_child_and_retry_without_watcher(registry, monkeypatch):
    monkeypatch.setattr(processes, "_roots", set())
    monkeypatch.setattr(processes, "_owned", set())
    monkeypatch.setattr(processes, "_restarting", threading.Event())
    processes._restarting.set()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    member = psutil.Process(child.pid)
    scans = []

    def tagged(generation):
        assert generation == recovery._generation
        scans.append(generation)
        # The initial discovery misses this child, which appears while its
        # service is shutting down. A retry must work even after retirement.
        return recovery.live({member}) if len(scans) > 1 else set()

    monkeypatch.setattr(recovery, "_tagged_members", tagged)
    root = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        processes.track(root)
        assert processes.stop_remaining()
        assert not recovery.live({member}) and recovery.guard_pid() is None
        child.wait(timeout=3)
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        member = psutil.Process(child.pid)
        assert processes.stop_remaining()
        assert not recovery.live({member})
    finally:
        for proc in (root, child):
            proc.kill()
            proc.wait(timeout=3)


def test_restart_deadline_includes_launch_lock(monkeypatch):
    monkeypatch.setattr(processes, "_restarting", threading.Event())
    monkeypatch.setattr(processes, "stop_remaining", lambda: pytest.fail("expired sweep"))
    results = []
    with processes._launches:
        thread = threading.Thread(target=lambda: results.append(processes.prepare_restart(0.1)))
        thread.start()
        thread.join(1)
        assert results == [False]
    thread.join(2)


@pytest.mark.parametrize("service", ["chromedriver", "Xvfb"])
@pytest.mark.parametrize("registered", [True, False])
def test_first_service_crash_before_readiness(registry, registered, service):
    """A crash on either side of registration must leave a recoverable identity."""
    if not shutil.which(service):
        pytest.skip(f"requires {service}")
    script = """
import sys, time, json
from pathlib import Path
from Framework.Utilities import browser_recovery as rec, browser_processes as bp

rec.start(Path(sys.argv[1]))
track = bp.track
def pause(process, **kwargs):
    armed = rec._manifest.exists() and rec.guard_pid() is not None
    if sys.argv[3] == "after":
        track(process, **kwargs)
    members = json.loads(rec._manifest.read_text())["members"] if rec._manifest.exists() else []
    print(json.dumps([process.pid, armed, members]), flush=True)
    time.sleep(30)

bp.track = pause
if Path(sys.argv[2]).name == "Xvfb":
    # Readiness must never start before registration.
    from types import SimpleNamespace
    bp.select = SimpleNamespace(select=lambda *args: sys.exit(2))
    bp.Xvfb(800, 600, 16).start()
else:
    class SlowService(bp.ChromeService):
        def is_connectable(self):
            sys.exit(2)
    SlowService(executable_path=sys.argv[2]).start()
"""
    parent = subprocess.Popen(
        [sys.executable, "-c", script, str(registry), shutil.which(service),
         "after" if registered else "before"],
        stdout=subprocess.PIPE, text=True,
    )
    driver = None
    try:
        import select

        assert select.select([parent.stdout], [], [], 10)[0]
        pid, armed, members = json.loads(parent.stdout.readline())
        driver = psutil.Process(pid)
        assert armed
        assert (recovery._identity(driver) in members) == registered
        parent.kill()
        parent.wait(timeout=3)
        wait_for(lambda: not recovery.live({driver}) and not list(registry.glob("owner-*.json")))
    finally:
        parent.kill()
        parent.wait()
        if driver:
            recovery.stop({driver})


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("Xvfb"), reason="Linux Xvfb")
def test_displayfd_registry_verifies_display_and_restores_environment(tmp_path, monkeypatch):
    from Framework.Utilities import x11_utils

    monkeypatch.setattr(x11_utils, "_XVFB_REGISTRY", tmp_path / "displays.json")
    monkeypatch.setenv("DISPLAY", ":9876")
    display = processes.Xvfb(800, 600, 16)
    display.start()
    try:
        pid = display.proc.pid
        x11_utils.remember_xvfb(pid, display.new_display + 1)
        assert x11_utils.cleanup_orphaned_xvfb() == []
        assert display.proc.poll() is None
        x11_utils.remember_xvfb(pid, display.new_display)
        assert x11_utils.cleanup_orphaned_xvfb() == [pid]
    finally:
        display.stop()
    assert os.environ["DISPLAY"] == ":9876"
