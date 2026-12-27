"""Process ownership for the single deployment served by this node process.

Keep psutil identities (PID and creation time) across test-case deliveries. A
browser may outlive its parent, so collect descendants *before* closing a
driver. Never search the host by executable name, display number or port.
"""

import json
import os
import select
import subprocess
import threading
import time
from contextlib import contextmanager

import psutil
from selenium.webdriver.chrome.service import Service

from Framework.Utilities import browser_recovery
from Framework.Utilities.browser_recovery import live as _live


_roots = set()
_owned = set()
_lock = threading.Lock()
_local = threading.local()

# The performance handlers collect per-user failures as metrics. Keep a
# teardown failure visible to the node even when the step is optional.
journey_cleanup_failed = threading.Event()


class Action:
    """Cancellation and the single browser used by one worker invocation."""

    def __init__(self):
        self.cancelled = threading.Event()
        self.target = None
        self.deadline = None


@contextmanager
def action_scope(action, journey):
    _local.action = action
    _local.journey = journey
    try:
        yield
    finally:
        del _local.action, _local.journey


def in_journey():
    return getattr(_local, "journey", None) is not None


def parallel():
    from Framework.Utilities import CommonUtil

    return in_journey() or getattr(CommonUtil, "load_testing", False)


def action_cancelled():
    action = getattr(_local, "action", None)
    return action is not None and action.cancelled.is_set()


_restarting = threading.Event()
_launches = threading.Condition()
_in_flight = 0


@contextmanager
def launch():
    """Reserve a launch through registration without serializing sibling launches."""
    global _in_flight
    with _launches:
        check_launch()
        _in_flight += 1
    try:
        yield
    finally:
        with _launches:
            _in_flight -= 1
            _launches.notify_all()


def playwright_transport(playwright):
    """Playwright moved its pipe from Connection to the context manager's client."""
    manager = getattr(getattr(playwright, "stop", None), "__self__", None)
    connection = getattr(getattr(playwright, "_impl_obj", None), "_connection", None)
    for owner in (getattr(manager, "_client", None), connection):
        process = getattr(getattr(owner, "_transport", None), "_proc", None)
        if isinstance(getattr(process, "pid", None), int):
            return process
    # Never infer a transport from the Node's other children during parallel launches.
    return None


def prepare_restart(timeout=15, *, stop_children=None):
    """A frozen worker must not block watchdog recovery or allow another launch."""
    # Retirement can hold _launches while waiting on I/O. Even acquiring
    # that lock must be covered by the watchdog's deadline.
    deadline = time.monotonic() + timeout
    _restarting.set()
    verified = threading.Event()

    def cleanup():
        try:
            with _launches:
                if not _launches.wait_for(
                    lambda: _in_flight == 0, max(0, deadline - time.monotonic())
                ) or time.monotonic() >= deadline:
                    return
            if not stop_remaining():
                return
            if time.monotonic() >= deadline:
                return
            if stop_children is not None:
                stop_children()
                # A driver launch already in flight may have registered late.
                if not stop_remaining():
                    return
            if time.monotonic() < deadline:
                verified.set()
        except Exception as error:
            print(f"[watchdog] Browser verification failed: {error}", flush=True)

    worker = threading.Thread(target=cleanup, name="zeuz_verify_browsers", daemon=True)
    worker.start()
    worker.join(max(0, deadline - time.monotonic()))
    return verified.is_set()


def restart_failed():
    _restarting.clear()


def check_launch():
    if _restarting.is_set():
        raise RuntimeError("Browser launch cancelled during node restart")
    if action_cancelled():
        raise RuntimeError("Browser launch cancelled after action timeout")


def using_browser(root):
    action = getattr(_local, "action", None)
    if action is not None:
        action.target = root


def log_timeout():
    """Leave room for the action to return even if the diagnostic read stalls."""
    deadline = getattr(getattr(_local, "action", None), "deadline", None)
    if deadline is None:
        return 2.0
    return max(0, min(2.0, (deadline - time.monotonic()) - 0.05))


def direct_children(root):
    if root is None:
        return set()
    try:
        return set(root.children()) if root.is_running() else set()
    except psutil.NoSuchProcess:
        return set()


def track(process, *, include_children=False, shared=False):
    """Register a Popen/asyncio subprocess started by this node."""
    if process is None or process.returncode is not None:
        return
    try:
        root = psutil.Process(process.pid)
        if root.ppid() != os.getpid():
            return
        with _lock:
            _roots.add(root)
            _owned.add(root)
            browser_recovery.publish(_owned)
            if not shared and in_journey():
                _local.journey.add(root)
        if include_children:
            # Also cover a driver that crashes or exits on an explicit close
            # before the final run snapshot.
            descendants = root.children(recursive=True)
            with _lock:
                _owned.update(descendants)
                browser_recovery.publish(_owned)
                if not shared and in_journey():
                    _local.journey.update(descendants)
        return root
    except psutil.NoSuchProcess:
        pass


class Xvfb:
    """Use Xvfb's atomic display allocation and own the child before readiness."""

    def __init__(self, width, height, colordepth):
        self.screen = f"{width}x{height}x{colordepth}"
        self.proc = self.new_display = None

    def start(self):
        self.previous = os.environ.get("DISPLAY")
        with _lock:
            browser_recovery.arm(_owned)
        self.proc = subprocess.Popen(
            ["Xvfb", "-displayfd", "1", "-nolisten", "tcp", "-screen", "0", self.screen],
            stdout=subprocess.PIPE, env=browser_recovery.browser_env(),
        )
        try:
            track(self.proc, shared=True)
            with self.proc.stdout as output:
                if not select.select([output], [], [], 5)[0]:
                    raise TimeoutError("Xvfb did not start")
                self.new_display = int(output.readline())
            os.environ["DISPLAY"] = f":{self.new_display}"
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.new_display is not None and os.environ.get("DISPLAY") == f":{self.new_display}":
            if self.previous is None:
                os.environ.pop("DISPLAY", None)
            else:
                os.environ["DISPLAY"] = self.previous
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)


class ChromeService(Service):
    """Register ChromeDriver before the new-session request can block."""

    @launch()
    def start(self):
        self.env = browser_recovery.browser_env(self.env)
        # A crash between spawn and registration must leave a recoverable
        # generation, even on the first launch after idle retirement.
        with _lock:
            browser_recovery.arm(_owned)
        super().start()

    def _start_process(self, path):
        super()._start_process(path)
        # Selenium's readiness loop can block for seconds after Popen.
        track(self.process)


def track_driver(driver):
    return track(
        getattr(getattr(driver, "service", None), "process", None),
        include_children=True,
    )


def snapshot(journey=None):
    with _lock:
        roots = set(_roots) if journey is None else _roots.intersection(journey)
    alive = _live(roots)
    children = set()
    for proc in alive:
        try:
            children.update(proc.children(recursive=True))
        except psutil.NoSuchProcess:
            pass
    with _lock:
        _roots.difference_update(roots - alive)
        _owned.difference_update(roots - alive)
        _owned.update(children)
        browser_recovery.publish(_owned)
        if journey is not None:
            journey.update(children)
            return set(journey)
        return set(_owned)


def log_memory(run_id, case, phase):
    """Optional diagnostics. Never emit process arguments, URLs or credentials."""
    from Framework.Utilities import CommonUtil

    try:
        rows = []
        for proc in sorted(_live(snapshot()) | {psutil.Process()}, key=lambda p: p.pid):
            try:
                role = proc.name()
                if "chrom" in role.lower():
                    for arg in proc.cmdline():
                        if arg in (
                            "--type=renderer",
                            "--type=gpu-process",
                            "--type=utility",
                            "--type=zygote",
                        ):
                            role = arg.split("=")[1]
                            break
                try:
                    memory = proc.memory_full_info()
                except psutil.AccessDenied:
                    memory = proc.memory_info()
                row = dict(
                    pid=proc.pid, role=role, rss_mib=round(memory.rss / 2**20, 1)
                )
                if hasattr(memory, "pss"):
                    row["pss_mib"] = round(memory.pss / 2**20, 1)
                rows.append(row)
            except psutil.NoSuchProcess:
                continue
        sample = dict(run_id=run_id, case=case, phase=phase, processes=rows)
        CommonUtil.ExecLog("browser cleanup", "BROWSER_MEMORY " + json.dumps(sample), 1)
    except Exception as error:
        CommonUtil.ExecLog("browser cleanup", f"Memory sample unavailable: {error}", 2)


def stop_remaining():
    """Run boundary only. Individual action timeouts must never sweep the node."""
    # Refuse to sweep a launch still registering. Once idle, keep new
    # reservations out until both scans and watcher retirement are finished.
    with _launches:
        if _in_flight:
            return False
        members = browser_recovery.remaining_members() | snapshot()
        _stop(members, scan=False)
        if members:
            late = browser_recovery.remaining_members() - members
            if late:
                _stop(late)
        with _lock:
            if _owned:
                return False
            return browser_recovery.retire_idle_guard()


def stop_journey(journey):
    with _lock:
        members = set(journey)
    return _stop(members)


def interrupt_browser(root):
    # Keep the Playwright transport alive for close() on its owning thread.
    with _lock:
        if root not in _owned:
            return
    return _stop({root})


def _stop(processes, *, scan=True):
    with _lock:
        roots = processes & _roots
    for proc in _live(roots or processes) if scan else ():
        try:
            processes.update(proc.children(recursive=True))
        except psutil.NoSuchProcess:
            pass

    def log(message, level):
        from Framework.Utilities import CommonUtil

        CommonUtil.ExecLog("browser cleanup", message, level)

    # Do not acquire framework logging locks while recovering a stuck worker.
    alive = browser_recovery.stop(processes, log=None if _restarting.is_set() else log)
    with _lock:
        _roots.difference_update(processes - alive)
        _owned.difference_update(processes - alive)
        _owned.update(alive)
        browser_recovery.publish(_owned)
        return not alive


def close_with_timeout(close, name, timeout=10):
    """Bound blocking WebDriver and Xvfb calls. Playwright must use its owner."""
    errors = []

    def quit_session():
        try:
            close()
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(
        target=quit_session, name="zeuz_browser_close", daemon=True
    )
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError(f"{name} timed out")
    if errors:
        raise errors[0]
