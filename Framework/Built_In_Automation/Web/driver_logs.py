"""Keep unread WebDriver records available without growing ChromeDriver."""

import gzip
import json
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager

from Framework.Utilities import browser_processes


# One deployment per interpreter. A repeated case ID can still have a new
# report directory, so use an identity for each invocation.
_report = time.time_ns() // 1_000_000


def begin_case():
    """Detach outstanding diagnostics from the previous case's report."""
    global _report
    _report = time.time_ns() // 1_000_000


def performance_enabled(capabilities):
    return any(
        capabilities.get(key, {}).get("performance", "OFF") != "OFF"
        for key in ("goog:loggingPrefs", "ms:loggingPrefs")
    )


class DriverLogs:
    """One private, compressed temporary file per nonempty queue per driver.

    WebDriver reads are destructive. Save drained batches until the raw reader
    asks for them, or a capture boundary explicitly clears performance events.
    No timer thread touches the driver or shares records between sessions.
    """

    def __init__(self, driver, capabilities):
        self._read = driver.get_log
        # A stalled WebDriver command must never block timeout cleanup.
        self._read_lock = threading.Lock()
        self._poll = None
        # One outstanding poll per driver. A late console batch is consumed
        # on the next caller thread, separately from the destructive raw read.
        self._console = deque()
        self._lock = threading.Lock()
        self._closed = False
        self._files = {}
        self._pending = {}
        self._next_read = 0
        self.performance = performance_enabled(capabilities)
        driver.get_log = self.get_log

    def flush(self, write_console, warn, *, force):
        browser_processes.using_browser(None)
        if self._poll is not None and self._poll.is_alive():
            return
        origin = _report
        self._report_console(origin, write_console)
        now = time.monotonic()
        if not force and now < self._next_read:
            return
        budget = browser_processes.log_timeout()
        if budget <= 0:
            return
        self._next_read = now + 2
        # Only WebDriver I/O runs off-thread. Keep report writes on the calling
        # journey, and never schedule more reads behind a stalled one.
        errors = []
        expired = threading.Event()
        self._poll = threading.Thread(
            target=self._collect, args=(origin, write_console, errors, expired),
            name="zeuz_log_poll", daemon=True,
        )
        self._poll.start()
        self._poll.join(budget)
        if self._poll.is_alive():
            expired.set()
            warn("WebDriver log read exceeded its diagnostic timeout", 2)
        for message in errors:
            warn(message, 2)
        self._report_console(origin, write_console)

    def _report_console(self, case, write_console):
        while self._console and case is _report:
            try:
                origin, finished, writer, batch = self._console.popleft()
            except IndexError:  # Concurrent close.
                return
            # A destructive read can span two cases. Only WebDriver rows
            # timestamped in the new case (epoch ms) belong to its writer.
            if origin is not case:
                if finished is not case:
                    continue
                writer = write_console
                batch = [row for row in batch
                         if isinstance(row.get("timestamp"), (int, float))
                         and row["timestamp"] >= case]
            if writer is not None and batch:
                writer(batch)

    def _collect(self, origin, writer, errors, expired):
        for kind in ("browser", "performance"):
            if expired.is_set():
                return
            if kind == "performance" and not self.performance:
                continue
            try:
                self.drain(kind, origin, expired, writer)
            except Exception as error:
                errors.append(f"Unable to collect WebDriver {kind} logs: {type(error).__name__}")

    def drain(self, kind, origin=None, expired=None, writer=None):
        with self._read_lock:
            # Retry a failed archive before removing another batch from the
            # driver. A transient disk error must not disable future drains.
            with self._lock:
                if self._closed:
                    return []
                pending = self._pending.get(kind)
            if pending:
                self._archive(kind, pending)
                with self._lock:
                    self._pending.pop(kind, None)
                    if self._closed:
                        return []
            # A raw read can outlast both the poll budget and the original case.
            if expired is not None and (expired.is_set() or origin is not _report):
                return []
            rows = self._read(kind)
            if not rows:
                return []
            if kind == "browser" and origin is not None:
                with self._lock:
                    if not self._closed:
                        self._console.append((origin, _report, writer, rows))
            return self._archive(kind, rows)

    def _archive(self, kind, rows):
        with self._lock:
            if self._closed:
                return []
            # The reader owns this file while writing. Close never waits for gzip.
            stream = self._files.pop(kind, None)
        try:
            if stream is None:
                stream = tempfile.TemporaryFile()
            start = stream.seek(0, 2)
            try:
                with gzip.GzipFile(fileobj=stream, mode="wb", compresslevel=1) as batch:
                    for row in rows:
                        batch.write(json.dumps(row).encode() + b"\n")
                stream.flush()
            except Exception:
                stream.truncate(start)
                raise
        except Exception:
            with self._lock:
                if not self._closed:
                    self._pending[kind] = rows
            raise
        finally:
            if stream is not None:
                with self._lock:
                    if not self._closed:
                        self._files[kind] = stream
                        stream = None
                if stream is not None:
                    stream.close()
        return rows

    @contextmanager
    def entries(self, log_type):
        """Detach this read's batches so capture can iterate without holding the lock."""
        with self._read_lock:
            # If the live read fails, the caller can retry the saved entries.
            live = self._read(log_type)
            with self._lock:
                stream = self._files.pop(log_type, None)
                pending = self._pending.pop(log_type, ())

        def records():
            if stream is not None:
                stream.seek(0)
                with gzip.GzipFile(fileobj=stream, mode="rb") as batches:
                    for line in batches:
                        yield json.loads(line)
            yield from pending
            yield from live

        try:
            yield records() if stream is not None or pending else live
        finally:
            if stream is not None:
                stream.close()

    def get_log(self, log_type):
        with self.entries(log_type) as rows:
            if not isinstance(rows, list):
                return list(rows)
            return rows

    def discard_performance(self):
        # Serialize with the writer so an old batch cannot return after discard.
        with self._read_lock, self._lock:
            self._pending.pop("performance", None)
            stream = self._files.pop("performance", None)
        if stream is not None:
            stream.close()

    def close(self, driver):
        # Break the driver -> get_log -> original bound method -> driver cycle.
        if getattr(driver, "get_log", None) == self.get_log:
            del driver.get_log
        with self._lock:
            self._closed = True
            self._console.clear()
            files, self._files = self._files, {}
            self._pending.clear()
        for stream in files.values():
            stream.close()
