"""Watch a folder (usually Downloads) for newly downloaded zip files.

Polling keeps this dependency-free and works the same on every platform. Files that
already exist when watching starts are ignored; a new file is reported once its size
and timestamp have stopped changing and it opens as a valid zip, so half-finished
downloads are never picked up.
"""
from __future__ import annotations

import os
import threading
import zipfile
from pathlib import Path
from typing import Callable


def _signature(entry: os.DirEntry) -> tuple[int, int]:
    st = entry.stat()
    return st.st_size, st.st_mtime_ns


def _is_candidate(name: str) -> bool:
    return name.lower().endswith(".zip") and not name.startswith((".", "~$"))


def _complete_zip(path: str) -> bool:
    try:
        with open(path, "rb"):
            pass
        return zipfile.is_zipfile(path)
    except OSError:  # still locked by the browser, or gone again
        return False


class FolderWatcher:
    def __init__(self, folder: str | Path, on_new: Callable[[Path], None],
                 interval: float = 2.0, settle_polls: int = 2):
        self.folder = Path(folder)
        self.on_new = on_new
        self.interval = interval
        self.settle_polls = settle_polls
        self._done: dict[str, tuple[int, int]] = {}            # already handled (or pre-existing)
        self._pending: dict[str, tuple[tuple[int, int], int]] = {}  # path -> (signature, stable polls)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _scan(self) -> dict[str, tuple[int, int]]:
        found = {}
        with os.scandir(self.folder) as it:
            for entry in it:
                try:
                    if entry.is_file() and _is_candidate(entry.name):
                        found[entry.path] = _signature(entry)
                except OSError:
                    continue
        return found

    def snapshot(self) -> None:
        """Remember what is already there, so only later downloads are reported."""
        self._done = self._scan()
        self._pending.clear()

    def poll(self) -> list[Path]:
        """Check the folder once; report and return files that just finished downloading."""
        current = self._scan()
        ready = []
        for path, sig in current.items():
            if self._done.get(path) == sig:
                continue
            old_sig, stable = self._pending.get(path, (None, 0))
            stable = stable + 1 if old_sig == sig else 1
            self._pending[path] = (sig, stable)
            if stable >= self.settle_polls and _complete_zip(path):
                self._done[path] = sig
                del self._pending[path]
                ready.append(Path(path))
        for path in list(self._pending):
            if path not in current:
                del self._pending[path]
        for path in ready:
            self.on_new(path)
        return ready

    def start(self) -> None:
        if not self.folder.is_dir():
            raise FileNotFoundError(f"Folder not found: {self.folder}")
        self.stop()
        self.snapshot()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="folder-watcher", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        stop = self._stop
        while not stop.wait(self.interval):
            try:
                self.poll()
            except OSError:
                pass  # folder temporarily unavailable (e.g. network drive); try again next time

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)
        self._thread = None
