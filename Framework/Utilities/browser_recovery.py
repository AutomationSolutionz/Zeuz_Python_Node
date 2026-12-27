"""Crash recovery for local browser processes. Also runs outside the Node interpreter.

Only the Node writes its private manifest. The detached watcher and the next
Node startup can both recover it, serializing on the abandoned file itself.
This module must work without importing ZeuZ, Selenium or Playwright.
"""

import hashlib
import json
import logging
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import uuid

import psutil


_LOG = logging.getLogger(__name__)
_generation = uuid.uuid4().hex
_TAG = "ZEUZ_BROWSER_OWNER"
_guard = None
_manifest = None
_DUMPS = Path(__file__).resolve().parents[2] / "AutomationLog" / "watchdog"


def _directory():
    # Never apply a manifest from a different host, PID namespace or checkout.
    scope = [os.uname().nodename, str(Path(__file__).resolve())]
    if sys.platform.startswith("linux"):
        scope += [
            os.readlink("/proc/self/ns/pid"),
            Path("/proc/sys/kernel/random/boot_id").read_text(),
        ]
    key = hashlib.sha256(repr(scope).encode()).hexdigest()[:24]
    return Path.home() / ".zeuz" / "browser-recovery" / key


def enabled():
    return _manifest is not None


def browser_env(env=None):
    """Tag only local launches. Never mutate the Node's environment or a CDP peer."""
    source = os.environ if env is None else env
    if not enabled():
        return source
    return {**source, _TAG: _generation}


def _tagged_members(generation):
    """Recover even a reparented Chromium child born between two snapshots.

    Restrict inspection to same-user browser executables. A name alone never
    proves ownership. A new interpreter (including execve) gets a fresh tag.
    """
    found = set()
    if not generation or os.name != "posix":
        return found
    for proc in psutil.process_iter():
        try:
            if proc.pid <= 1 or not proc.name().lower().startswith(
                (
                    "xvfb",
                    "chrome",
                    "chromium",
                    "google chrome",
                    "headless_shell",
                    "msedge",
                    "microsoft edge",
                    "firefox",
                    "webkit",
                )
            ):
                continue
            if (
                proc.uids().real == os.getuid()
                and proc.environ().get(_TAG) == generation
            ):
                found.add(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return found


def remaining_members():
    """Run boundary only. Never sweep a generation on a journey/action timeout."""
    if not enabled():
        return set()
    members = _tagged_members(_generation)
    try:
        identities = json.loads(_manifest.with_suffix(".observed").read_text())
    except FileNotFoundError:
        return members
    return members | _members({"members": identities})


def _save_observed(path, members):
    # Separate file so an observer cannot overwrite a concurrent registration.
    tmp = path.with_suffix(".observing")
    tmp.write_text(json.dumps([_identity(p) for p in members]))
    tmp.replace(path.with_suffix(".observed"))


def _identity(proc):
    return [proc.pid, proc.create_time()]


def _resolve(identity, *, owner=False):
    pid, created = identity
    if (
        type(pid) is not int
        or pid < (1 if owner else 2)
        or not isinstance(created, (int, float))
    ):
        raise ValueError("Invalid browser process identity")
    try:
        proc = psutil.Process(pid)
        if proc.create_time() != created or proc.status() == psutil.STATUS_ZOMBIE:
            return None
        if proc.uids().real != os.getuid():
            raise PermissionError("Process owner changed")
        return proc
    except psutil.NoSuchProcess:
        return None


def _observe_tree(record, parent_pid, roots):
    """Share one Linux /proc scan across registered children of the live Node.

    Return None to fall back to independent walks for detached roots. The
    Node's other children (including the observer itself) are never seeds.
    """
    owner = _resolve(record["owner"], owner=True)
    if not owner or owner.pid != parent_pid:
        return None
    by_parent = {}
    for child in owner.children(recursive=True):
        try:
            by_parent.setdefault(child.ppid(), []).append(child)
        except psutil.NoSuchProcess:
            continue
    # psutil equality includes creation time. A matching PID alone is unsafe.
    if not roots.issubset(by_parent.get(owner.pid, ())):
        return None
    pending = list(roots)
    descendants = set()
    while pending:
        parent = pending.pop()
        children = by_parent.pop(parent.pid, ())
        if not children or not parent.is_running():
            continue
        for child in children:
            try:
                if child.create_time() >= parent.create_time():
                    pending.append(child)
                    if child.uids().real == os.getuid():
                        descendants.add(child)
            except psutil.NoSuchProcess:
                continue
    return descendants


def _members(record, *, expand=True, observer_parent=None):
    # Descendants may have been reparented, including after a driver crash.
    members = set()
    for identity in record["members"]:
        proc = _resolve(identity)
        if proc is not None:
            members.add(proc)
    if not expand:
        return members
    pids = {p.pid for p in members}
    roots = set()
    for proc in members:
        try:
            if proc.ppid() not in pids:
                roots.add(proc)
        except psutil.NoSuchProcess:
            pass
    if observer_parent and len(roots) > 1 and sys.platform.startswith("linux"):
        try:
            descendants = _observe_tree(record, observer_parent, roots)
            if descendants is not None:
                return members | descendants
        except (psutil.Error, OSError):
            # An unrelated child can be inaccessible even on a healthy Node.
            pass
    for proc in roots:
        try:
            members.update(
                p for p in proc.children(recursive=True) if p.uids().real == os.getuid()
            )
        except psutil.NoSuchProcess:
            pass
    return members


def sample(processes):
    """No command lines, URLs, environment variables or browser content."""
    result = {"unix_time": time.time(), "browser_rss_bytes": {}}
    try:
        result["available_bytes"] = psutil.virtual_memory().available
        result["load_average"] = psutil.getloadavg()
        for proc in processes:
            try:
                if proc.is_running():
                    result["browser_rss_bytes"][proc.pid] = proc.memory_info().rss
            except psutil.Error:
                continue
        if sys.platform.startswith("linux"):
            result["memory_pressure"] = (
                Path("/proc/pressure/memory").read_text().strip()
            )
    except (OSError, psutil.Error):
        pass
    return result


def stall_sample():
    try:
        if _manifest and _manifest.exists():
            return sample(_members(json.loads(_manifest.read_text())))
    except (ValueError, OSError, psutil.Error):
        pass
    return sample([])


def live(processes):
    alive = set()
    for proc in processes:
        try:
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                alive.add(proc)
        except psutil.NoSuchProcess:
            pass
    return alive


def _wait(processes, seconds):
    # Don't reap children out from under asyncio or Selenium's Popen.
    deadline = time.monotonic() + seconds
    while processes := live(processes):
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    return processes


def stop(processes, log=None):
    """Signal only the given psutil identities and return unverified survivors."""
    alive = _wait(processes, 0.5)
    for method in ("terminate", "kill"):
        if not alive:
            break
        if log:
            log(f"{method} remaining browser PIDs {sorted(p.pid for p in alive)}", 2)
        for proc in alive:
            try:
                getattr(proc, method)()
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                if log:
                    log(f"Access denied for PID {proc.pid}", 3)
        alive = _wait(alive, 2)
    return alive


def _recover(path, last_sample=None):
    import fcntl

    try:
        with path.open() as stream:
            record = json.load(stream)
            owner = _resolve(record["owner"], owner=True)
            generation = record.get("generation")
            # execve retains PID and creation time. Only this PID itself can
            # declare its prior interpreter superseded, never a sibling watcher.
            replaced = (
                owner is not None
                and owner.pid == os.getpid()
                and generation
                and generation != _generation
            )
            if owner is not None and not replaced:
                return True
            fcntl.flock(stream, fcntl.LOCK_EX)
            # A live owner can atomically replace the file between open and
            # the identity check. Never unlink or act on an older generation.
            if not os.path.samestat(os.fstat(stream.fileno()), path.stat()):
                return _recover(path, last_sample)
            observed = path.with_suffix(".observed")
            if observed.exists():
                record["members"].extend(json.loads(observed.read_text()))
            members = _members(record) | _tagged_members(generation)
            report = dict(
                owner=record["owner"],
                last_sample=last_sample,
                at_recovery=sample(members),
            )
            survivors = stop(members)
            # A service may spawn a tagged child while handling termination.
            late = _tagged_members(generation) - survivors
            if late:
                survivors.update(stop(late))
                survivors.update(_tagged_members(generation))
            report["survivors"] = sorted(p.pid for p in survivors)
            if survivors:
                _save_observed(path, survivors)
            else:
                path.unlink()
                observed.unlink(missing_ok=True)
            try:
                _DUMPS.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    dir=_DUMPS,
                    delete=False,
                    prefix=f"recovery_pid{record['owner'][0]}_",
                    suffix=".tmp",
                ) as out:
                    json.dump(report, out)
                Path(out.name).replace(Path(out.name).with_suffix(".json"))
            except OSError:
                _LOG.exception("Could not save browser recovery diagnostics")
            return not report["survivors"]
    except FileNotFoundError:
        return not path.exists()
    except (OSError, ValueError, TypeError, KeyError, psutil.Error):
        _LOG.exception("Could not verify browser ownership in %s", path)
        return False


def start(directory=None):
    """Called once before accepting work. Never adopt a live sibling's sessions."""
    global _manifest
    if os.name != "posix":
        return
    directory = directory or _directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if directory.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Browser ownership directory must be private")
    for path in directory.glob("owner-*.json"):
        try:
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_uid != os.getuid()
            ):
                continue
        except FileNotFoundError:
            continue
        if not _recover(path):
            _LOG.warning("Browser recovery incomplete for %s", path)
    _manifest = directory / f"owner-{os.getpid()}-{uuid.uuid4().hex}.json"


def arm(processes):
    """Persist the generation before spawn. Called under the ownership lock."""
    if enabled() and (guard_pid() is None or _guard.stdin.closed or not _manifest.exists()):
        publish(processes, arming=True)


def publish(processes, *, arming=False):
    # Storage failures must not prevent the in-process cleanup from running.
    try:
        _publish(processes, arming=arming)
    except (OSError, psutil.Error):
        _LOG.exception("Could not update the browser crash watcher")


def _publish(processes, *, arming=False):
    """Called under browser_processes._lock after changing the ownership set."""
    global _guard
    if _manifest is None:
        return
    if not processes and not arming:
        # An empty local snapshot cannot disprove ownership of a reparented
        # descendant. Only verified run cleanup may remove the recovery data.
        return
    record = dict(
        owner=_identity(psutil.Process()),
        generation=_generation,
        members=[_identity(p) for p in processes],
    )
    tmp = _manifest.with_suffix(".tmp")
    tmp.write_text(json.dumps(record))
    tmp.replace(_manifest)
    # A previous retirement may have timed out after closing its pipe. Such
    # a watcher cannot protect a new session even if its PID is still live.
    if _guard is None or _guard.poll() is not None or _guard.stdin.closed:
        _guard = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                str(_manifest),
                str(_DUMPS),
                str(os.getpid()),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def guard_pid():
    guard = _guard
    return guard.pid if guard is not None and guard.poll() is None else None


def retire_idle_guard():
    """Called with launch and ownership locks held after verified cleanup."""
    global _guard
    guard = _guard
    if not enabled():
        return True
    if _manifest.exists() and _members(json.loads(_manifest.read_text()), expand=False):
        return False
    try:
        # Keep the manifest available for startup recovery until verification
        # succeeds. A byte distinguishes planned retirement from owner death.
        if guard is not None and not guard.stdin.closed:
            try:
                os.write(guard.stdin.fileno(), b"q")
            except BrokenPipeError:
                pass
            finally:
                guard.stdin.close()
        if guard is not None:
            try:
                guard.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                # Only our own idle Popen child, never a browser or another Node.
                guard.kill()
                guard.wait(timeout=0.5)
            _guard = None
        # Consume even a final observation written during retirement. Never
        # claim success or discard recovery evidence if a process survived.
        late = remaining_members()
        if late:
            publish(late)
            return False
        _manifest.unlink(missing_ok=True)
        _manifest.with_suffix(".observed").unlink(missing_ok=True)
        _manifest.with_suffix(".observing").unlink(missing_ok=True)
        return True
    except (OSError, subprocess.TimeoutExpired):
        _LOG.exception("Could not retire idle browser watcher")
        return False


def _watch(path, parent_pid):
    # Only the Node holds the write end. The separate session survives a
    # terminal hangup, SIGKILL to the Node, or faulthandler's immediate exit.
    last_sample = None
    observed = None
    while True:
        try:
            record = json.loads(path.read_text())
            if observed is None:
                # A previous watcher may be the only witness to a detached
                # child. Validate saved PID, start time and UID before merging.
                try:
                    saved = json.loads(path.with_suffix(".observed").read_text())
                except FileNotFoundError:
                    saved = []
                observed = _members({"members": saved}, expand=False)
            members = _members(record, observer_parent=parent_pid)
            members.update(live(observed - members))
            if members != observed:
                _save_observed(path, members)
                observed = members
            last_sample = sample(members)
        except FileNotFoundError:
            observed = None
            last_sample = None
        except (OSError, ValueError, psutil.Error):
            pass
        # A forked worker may have inherited a copy of the pipe. Check the
        # parent as well, so that worker cannot keep a dead Node's watcher idle.
        if os.getppid() != parent_pid:
            break
        if select.select([sys.stdin], [], [], 2)[0]:
            if os.read(sys.stdin.fileno(), 1) == b"q":
                return True
            break
    # The pipe can close slightly before the kernel marks the Node dead.
    try:
        owner = json.loads(path.read_text())["owner"]
        for _ in range(40):
            if _resolve(owner, owner=True) is None:
                break
            time.sleep(0.05)
    except FileNotFoundError:
        return True
    return _recover(path, last_sample)


if __name__ == "__main__":
    _DUMPS = Path(sys.argv[2])
    sys.exit(0 if _watch(Path(sys.argv[1]), int(sys.argv[3])) else 1)
