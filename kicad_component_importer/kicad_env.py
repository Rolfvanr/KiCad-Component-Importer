"""Locating KiCad (config folder, kicad-cli) and editing the global library tables."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .sexpr import parse, quote

WINDOWS = sys.platform == "win32"
_NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}


class CliError(RuntimeError):
    pass


class LibTableConflict(RuntimeError):
    pass


def _version_key(name: str):
    try:
        return tuple(int(p) for p in name.split("."))
    except ValueError:
        return None


def _config_bases() -> list[Path]:
    home = Path.home()
    if WINDOWS:
        return [Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "kicad"]
    if sys.platform == "darwin":
        return [home / "Library" / "Preferences" / "kicad"]
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    return [xdg / "kicad", home / ".var" / "app" / "org.kicad.KiCad" / "config" / "kicad"]


def find_config_dir() -> Path | None:
    """Newest versioned KiCad config folder that has a global library table."""
    found = []
    for base in _config_bases():
        if not base.is_dir():
            continue
        for d in base.iterdir():
            key = _version_key(d.name)
            if key and d.is_dir() and ((d / "sym-lib-table").exists() or (d / "fp-lib-table").exists()):
                found.append((key, d))
    return max(found)[1] if found else None


def find_kicad_cli() -> Path | None:
    found = []
    if WINDOWS:
        roots = {os.environ.get(v) for v in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")}
        for root in filter(None, roots):
            base = Path(root) / "KiCad"
            if base.is_dir():
                for d in base.iterdir():
                    key, exe = _version_key(d.name), d / "bin" / "kicad-cli.exe"
                    if key and exe.exists():
                        found.append((key, exe))
    elif sys.platform == "darwin":
        exe = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
        if exe.exists():
            found.append(((0,), exe))
    if found:
        return max(found)[1]
    exe = shutil.which("kicad-cli")
    return Path(exe) if exe else None


class KiCadCli:
    def __init__(self, exe: Path):
        self.exe = Path(exe)

    def run(self, *args, timeout: int = 180) -> tuple[int, str]:
        proc = subprocess.run(
            [str(self.exe), *map(str, args)],
            capture_output=True, text=True, errors="replace",
            stdin=subprocess.DEVNULL, timeout=timeout, **_NO_WINDOW,
        )
        return proc.returncode, (proc.stdout + proc.stderr).strip()

    def version(self) -> str:
        try:
            rc, out = self.run("version", timeout=30)
            return out if rc == 0 else "unknown"
        except (OSError, subprocess.SubprocessError):
            return "not working"

    def upgrade_symbols(self, src: Path, dst: Path) -> None:
        rc, out = self.run("sym", "upgrade", "--force", "-o", dst, src)
        if rc != 0 or not dst.exists():
            raise CliError(f"KiCad could not read symbol file {src.name}: {out or f'exit code {rc}'}")

    def upgrade_footprints(self, src_dir: Path, dst_dir: Path) -> None:
        rc, out = self.run("fp", "upgrade", "--force", "-o", dst_dir, src_dir)
        if rc != 0 or not dst_dir.is_dir():
            raise CliError(f"KiCad could not read the footprint files: {out or f'exit code {rc}'}")


def _same_path(a: str, b: str) -> bool:
    norm = lambda p: os.path.normcase(os.path.normpath(os.path.abspath(os.path.expandvars(p))))
    return norm(a) == norm(b)


class LibTable:
    """A KiCad sym-lib-table or fp-lib-table file."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _read(self):
        text = self.path.read_text(encoding="utf-8-sig")
        table = next(parse(text).children(), None)
        if table is None or table.head not in ("sym_lib_table", "fp_lib_table"):
            raise ValueError(f"{self.path} is not a KiCad library table")
        return text, table

    def entries(self) -> dict[str, str]:
        _, table = self._read()
        result = {}
        for lib in table.children("lib"):
            name, uri = lib.first("name"), lib.first("uri")
            if name and uri:
                result[name.value(1)] = uri.value(1)
        return result

    def check(self, name: str, uri: str) -> bool:
        """True if already registered with this uri; raise if the name points elsewhere."""
        if not self.path.exists():
            raise FileNotFoundError(
                f"{self.path} does not exist. Start KiCad once so it creates its library tables.")
        existing = self.entries().get(name)
        if existing is None:
            return False
        if _same_path(existing, uri):
            return True
        raise LibTableConflict(
            f'A library named "{name}" already exists in {self.path.name} but points to\n'
            f"  {existing}\ninstead of\n  {uri}\n"
            "Pick another library name, or select that existing library in Settings.")

    def ensure(self, name: str, uri: str, descr: str = "") -> bool:
        """Register the library if needed. Returns True if an entry was added."""
        if self.check(name, uri):
            return False
        text, table = self._read()
        close = table.end - 1
        before = text[:close] if text[:close].endswith("\n") else text[:close] + "\n"
        entry = (f'  (lib (name {quote(name)})(type "KiCad")(uri {quote(uri)})'
                 f'(options "")(descr {quote(descr)}))\n')
        newline = "\r\n" if b"\r\n" in self.path.read_bytes() else "\n"  # keep the file's style
        shutil.copy2(self.path, self.path.with_name(self.path.name + ".bak-importer"))
        atomic_write(self.path, before + entry + text[close:], newline)
        return True


def atomic_write(path: Path, text: str, newline: str = "\n") -> None:
    tmp = path.with_name(path.name + ".tmp-importer")
    tmp.write_text(text, encoding="utf-8", newline=newline)
    os.replace(tmp, path)


def kicad_running() -> bool:
    names = ("kicad", "eeschema", "pcbnew")
    try:
        if WINDOWS:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                 errors="replace", timeout=15, **_NO_WINDOW).stdout.lower()
            return any(f'"{n}.exe"' in out for n in names)
        return any(subprocess.run(["pgrep", "-x", n], capture_output=True, timeout=15).returncode == 0
                   for n in names)
    except (OSError, subprocess.SubprocessError):
        return False
