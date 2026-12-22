"""Keep unread Selenium bridge records available without growing ChromeDriver."""

import gzip
import json
import tempfile
import threading


def performance_enabled(capabilities):
    return any(
        capabilities.get(key, {}).get("performance", "OFF") != "OFF"
        for key in ("goog:loggingPrefs", "ms:loggingPrefs")
    )


class BridgeLogs:
    """One private, compressed temporary file per nonempty queue per bridge.

    WebDriver reads are destructive. Save drained batches until the raw reader
    asks for them, or a capture boundary explicitly clears performance events.
    No timer thread touches the driver or shares records between sessions.
    """

    def __init__(self, driver, capabilities):
        self._read = driver.get_log
        self._lock = threading.Lock()
        self._files = {}
        self._pending = {}
        self.performance = performance_enabled(capabilities)
        driver.get_log = self.get_log

    def drain(self, kind):
        with self._lock:
            # A failed disk write must not lose the batch we already removed
            # from WebDriver. Leave subsequent events there until a raw read.
            if kind in self._pending:
                return []
            rows = self._read(kind)
            if not rows:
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

    def get_log(self, log_type):
        with self._lock:
            stream = self._files.get(log_type)
            if stream is None and log_type not in self._pending:
                return self._read(log_type)
            rows = []
            if stream is not None:
                stream.seek(0)
                with gzip.GzipFile(fileobj=stream, mode="rb") as batches:
                    rows.extend(json.loads(line) for line in batches)
            rows.extend(self._pending.get(log_type, ()))
            rows.extend(self._read(log_type))
            self._clear(log_type)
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
            for kind in list(self._files):
                self._clear(kind)
            self._pending.clear()
