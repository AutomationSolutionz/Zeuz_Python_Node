"""Keep unread WebDriver records available without growing ChromeDriver."""

import gzip
import json
import tempfile
import threading
import time
from contextlib import contextmanager

from Framework.Utilities import browser_processes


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
        self._lock = threading.Lock()
        self._closed = False
        self._files = {}
        self._pending = {}
        self._next_read = 0
        self.performance = performance_enabled(capabilities)
        driver.get_log = self.get_log

    def flush(self, write_console, warn, *, force):
        now = time.monotonic()
        if not force and now < self._next_read:
            return
        if self._poll is not None and self._poll.is_alive():
            return
        budget = browser_processes.log_timeout()
        if budget <= 0:
            return
        self._next_read = now + 2
        # Only WebDriver I/O runs off-thread. Keep report writes on the calling
        # journey, and never schedule more reads behind a stalled one.
        messages = []
        errors = []
        expired = threading.Event()
        self._poll = threading.Thread(
            target=self._collect, args=(messages, errors, expired),
            name="zeuz_log_poll", daemon=True,
        )
        self._poll.start()
        self._poll.join(budget)
        if self._poll.is_alive():
            expired.set()
            warn("WebDriver log read exceeded its diagnostic timeout", 2)
        for message in errors:
            warn(message, 2)
        if write_console is not None and messages:
            write_console(messages[0])

    def _collect(self, messages, errors, expired):
        for kind in ("browser", "performance"):
            if expired.is_set():
                return
            if kind == "performance" and not self.performance:
                continue
            try:
                rows = self.drain(kind)
                if kind == "browser" and rows:
                    messages.append(rows)
            except Exception as error:
                errors.append(f"Unable to collect WebDriver {kind} logs: {type(error).__name__}")

    def drain(self, kind):
        with self._read_lock:
            # A failed disk write must not lose the batch we already removed
            # from WebDriver. Leave subsequent events there until a raw read.
            with self._lock:
                if self._closed or kind in self._pending:
                    return []
            rows = self._read(kind)
            if not rows:
                return []
            return self._archive(kind, rows)

    def _archive(self, kind, rows):
        with self._lock:
            if self._closed:
                return []
            try:
                if kind not in self._files:
                    self._files[kind] = tempfile.TemporaryFile()
                stream = self._files[kind]
                start = stream.seek(0, 2)
                try:
                    with gzip.GzipFile(
                        fileobj=stream, mode="wb", compresslevel=1
                    ) as batch:
                        for row in rows:
                            batch.write(json.dumps(row).encode() + b"\n")
                    stream.flush()
                except Exception:
                    stream.truncate(start)
                    raise
            except Exception:
                self._pending[kind] = rows
                raise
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

    def _clear(self, kind):
        self._pending.pop(kind, None)
        stream = self._files.pop(kind, None)
        if stream is not None:
            stream.close()

    def discard_performance(self):
        # Avoid deserializing a long session's backlog just to discard it.
        with self._lock:
            self._clear("performance")

    def close(self, driver):
        # Break the driver -> get_log -> original bound method -> driver cycle.
        if getattr(driver, "get_log", None) == self.get_log:
            del driver.get_log
        with self._lock:
            self._closed = True
            for kind in list(self._files):
                self._clear(kind)
            self._pending.clear()
