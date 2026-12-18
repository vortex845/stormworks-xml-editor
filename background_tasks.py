"""Пул фоновых операций. Только главный поток распоряжается результатами и виджетами."""

from dataclasses import dataclass
from itertools import count
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, Slot


class _Results(QObject):
    finished = Signal(str, int, object, object)


class _Task(QRunnable):
    def __init__(self, results, key, serial, cancelled, function, args):
        super().__init__()
        self.results = results
        self.key = key
        self.serial = serial
        self.cancelled = cancelled
        self.function = function
        self.args = args

    def run(self):
        if self.cancelled.is_set():
            return
        try:
            result = self.function(*self.args)
            error = None
        except Exception as exc:
            result, error = None, exc
        if not self.cancelled.is_set():
            self.results.finished.emit(self.key, self.serial, result, error)


@dataclass
class _Request:
    serial: int
    cancelled: Event
    success: object
    failure: object


class BackgroundTasks(QObject):
    """Для каждого вида чтения актуален только последний запрос."""

    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self._results = _Results()
        self._results.finished.connect(self._deliver, Qt.QueuedConnection)
        self._requests = {}
        self._serial = count()
        self._closed = False

    def busy(self, key=None):
        return bool(self._requests) if key is None else key in self._requests

    def start(self, key, function, *args, success, failure, delay_ms=0):
        if self._closed:
            return
        previous = self._requests.get(key)
        if previous:
            previous.cancelled.set()
        request = _Request(next(self._serial), Event(), success, failure)
        self._requests[key] = request
        self.changed.emit()

        def submit():
            if not request.cancelled.is_set():
                self.pool.start(_Task(self._results, key, request.serial, request.cancelled, function, args))

        if delay_ms:
            QTimer.singleShot(delay_ms, self, submit)
        else:
            submit()

    @Slot(str, int, object, object)
    def _deliver(self, key, serial, result, error):
        request = self._requests.get(key)
        if request is None or request.serial != serial:
            return
        del self._requests[key]
        try:
            if error is None:
                request.success(result)
            else:
                request.failure(error)
        finally:
            self.changed.emit()

    def cancel(self, *keys):
        removed = False
        for key in keys:
            request = self._requests.pop(key, None)
            if request:
                request.cancelled.set()
                removed = True
        if removed:
            self.changed.emit()

    def shutdown(self):
        self._closed = True
        self.cancel(*self._requests)
        self.pool.clear()
