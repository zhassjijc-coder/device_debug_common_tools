from __future__ import annotations

import threading
from datetime import datetime, timezone
from collections import deque
from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt


class TrafficEntry(dict):
    def __missing__(self, key):
        if key == "hex":
            return self["data"].hex(" ").upper()
        if key == "text":
            return self["data"].decode("utf-8", errors="replace")
        raise KeyError(key)


class Hub(QObject):
    _wake = Signal()
    notice = Signal(str)
    connections_changed = Signal()
    counters_changed = Signal(object, object)
    MAX_EVENTS = 10000
    MAX_BYTES = 16 * 1024 * 1024

    def __init__(self, parent=None):
        super().__init__(parent)
        self._events = deque()
        self._bytes = self._sequence = self.evicted = 0
        self._scheduled = False
        self.connections = {}
        self.tx = self.rx = 0
        self._lock = threading.Lock()
        self._wake.connect(self._schedule, Qt.ConnectionType.QueuedConnection)

    @property
    def events(self):
        with self._lock:
            return tuple(self._events)

    def changes(self, after):
        with self._lock:
            first = self._events[0].sequence if self._events else self._sequence + 1
            entries = []
            for entry in reversed(self._events):
                if entry.sequence <= after:
                    break
                entries.append(entry)
            return first, self._sequence, reversed(entries)

    def log(self, source, direction, data=b"", note="", *, byte_count=None):
        raw = bytes(data)
        entry = TrafficEntry(time=datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds"),
                             source=str(source), direction=str(direction), data=raw, note=str(note))
        size = len(raw) if byte_count is None else byte_count
        with self._lock:
            self._sequence += 1
            entry.sequence = self._sequence
            self._events.append(entry)
            self._bytes += len(raw)
            while len(self._events) > self.MAX_EVENTS or self._bytes > self.MAX_BYTES:
                self._bytes -= len(self._events.popleft()["data"])
                self.evicted += 1
            if entry["direction"].upper() in ("TX", "SEND", "发送"):
                self.tx += size
            elif entry["direction"].upper() in ("RX", "RECEIVE", "接收"):
                self.rx += size
            if self._scheduled:
                return
            self._scheduled = True
        self._wake.emit()

    @Slot()
    def _schedule(self):
        QTimer.singleShot(80, self, self._publish)

    @Slot()
    def _publish(self):
        with self._lock:
            self._scheduled = False
            sent, received = self.tx, self.rx
        self.counters_changed.emit(sent, received)

    def set_notice(self, message):
        self.notice.emit(str(message))

    def register(self, name, sender):
        self.connections[name] = sender
        self.connections_changed.emit()

    def unregister(self, name):
        self.connections.pop(name, None)
        self.connections_changed.emit()

    def clear(self):
        with self._lock:
            self._events.clear()
            self._bytes = self.tx = self.rx = self.evicted = 0
        self.counters_changed.emit(0, 0)
