import traceback

from PySide6.QtCore import QThread, Signal

ACTIVE = set()  # running workers; the main window waits for them on close


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn())
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            traceback.print_exc()
            self.failed.emit(f"{type(exc).__name__}: {exc}")


def run_async(owner, fn, on_done, on_fail=None):
    """Run fn in a background thread and deliver the result on the UI thread."""
    w = Worker(fn)
    ACTIVE.add(w)
    w.done.connect(on_done)
    if on_fail:
        w.failed.connect(on_fail)
    w.finished.connect(lambda: ACTIVE.discard(w))
    w.start()
    return w


def wait_all(ms: int = 8000):
    for w in list(ACTIVE):
        w.wait(ms)
