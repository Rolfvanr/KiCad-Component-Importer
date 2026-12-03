"""Run with:  python -m unittest discover -s tests"""
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kicad_component_importer.watcher import FolderWatcher  # noqa: E402


def write_zip(path: Path, content: str = "x"):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("part/KiCad/part.kicad_sym", content)


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.found = []
        self.watcher = FolderWatcher(self.dir, self.found.append, interval=0.05, settle_polls=2)

    def tearDown(self):
        self.watcher.stop()
        shutil.rmtree(self.dir)

    def test_existing_files_ignored_and_new_file_reported_once_settled(self):
        write_zip(self.dir / "old.zip")
        self.watcher.snapshot()
        self.assertEqual(self.watcher.poll(), [])
        write_zip(self.dir / "LIB_new.zip")
        self.assertEqual(self.watcher.poll(), [])          # first sighting: wait until it is stable
        self.assertEqual(self.watcher.poll(), [self.dir / "LIB_new.zip"])
        self.assertEqual(self.watcher.poll(), [])          # reported only once
        self.assertEqual(self.found, [self.dir / "LIB_new.zip"])

    def test_incomplete_download_waits_for_real_zip(self):
        self.watcher.snapshot()
        (self.dir / "part.zip").write_bytes(b"")             # Firefox-style empty placeholder
        (self.dir / "part.zip.part").write_bytes(b"partial")
        for _ in range(4):
            self.assertEqual(self.watcher.poll(), [])
        (self.dir / "part.zip.part").unlink()
        write_zip(self.dir / "part.zip")
        self.watcher.poll()
        self.assertEqual(self.watcher.poll(), [self.dir / "part.zip"])

    def test_overwritten_file_reported_again(self):
        write_zip(self.dir / "a.zip")
        self.watcher.snapshot()
        time.sleep(0.02)
        write_zip(self.dir / "a.zip", content="a newer and longer version")
        self.watcher.poll()
        self.assertEqual(self.watcher.poll(), [self.dir / "a.zip"])

    def test_other_files_ignored(self):
        self.watcher.snapshot()
        (self.dir / "notes.txt").write_text("hello")
        (self.dir / "file.zip.crdownload").write_bytes(b"partial")
        self.watcher.poll()
        self.assertEqual(self.watcher.poll(), [])

    def test_background_thread(self):
        got = threading.Event()
        watcher = FolderWatcher(self.dir, lambda p: got.set(), interval=0.05)
        watcher.start()
        try:
            write_zip(self.dir / "LIB_bg.zip")
            self.assertTrue(got.wait(3), "watcher thread did not report the new zip")
        finally:
            watcher.stop()
        self.assertFalse(watcher.running)

    def test_missing_folder(self):
        with self.assertRaises(FileNotFoundError):
            FolderWatcher(self.dir / "nope", print).start()


if __name__ == "__main__":
    unittest.main()
