"""Write metadata off the input thread, preserving event order."""

import json
from contextlib import contextmanager
from queue import Full, Queue
from threading import Thread


@contextmanager
def trace_writer(path):
    pending = Queue(maxsize=2048)
    errors = []

    def send(event):
        if errors:
            raise errors[0]
        try:
            pending.put_nowait(event)
        except Full:
            raise OSError("Trace writer cannot keep up") from None

    def write():
        while (item := pending.get()) is not None:
            if not errors:
                try:
                    stream.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n")
                except (OSError, ValueError, TypeError) as exc:
                    errors.append(exc)

    with path.open("x", encoding="utf-8", buffering=1) as stream:
        worker = Thread(target=write, name="trace-writer")
        worker.start()
        try:
            yield send
        finally:
            pending.put(None)
            worker.join()
        if errors:
            raise errors[0]
