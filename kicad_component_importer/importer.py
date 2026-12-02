"""Scanning downloaded component packages and merging them into a KiCad library."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .kicad_env import CliError, KiCadCli, LibTable, atomic_write, kicad_running
from .sexpr import SexprError, parse, quote, splice

MODEL_EXTS = (".step", ".stp", ".wrl", ".wrz")
STEP_EXTS = (".step", ".stp")
DEFAULT_SYMBOL_VERSION = 20241209
MAX_FOLDER_FILES = 20000


class PackageError(RuntimeError):
    pass


def valid_library_name(name: str) -> bool:
    return bool(re.fullmatch(r"[\w.+\-]+(?: [\w.+\-]+)*", name))


def read_text(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


# --------------------------------------------------------------------------- scanning

@dataclass
class Package:
    source: Path
    name: str
    is_zip: bool
    symbols: list[str] = field(default_factory=list)          # relative posix paths
    legacy_symbols: list[str] = field(default_factory=list)
    footprints: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    symbol_names: list[str] = field(default_factory=list)

    @property
    def footprint_names(self) -> list[str]:
        return [Path(f).stem for f in self.footprints]

    @property
    def model_names(self) -> list[str]:
        return [Path(m).name for m in self.models]

    @property
    def importable(self) -> bool:
        return bool(self.symbols or self.legacy_symbols or self.footprints)


def _symbol_names_from_text(text: str) -> list[str]:
    lib = next(parse(text).children("kicad_symbol_lib"), None)
    return [s.value(1) for s in lib.children("symbol")] if lib else []


def scan_package(path: str | Path) -> Package:
    """Find the KiCad files inside a downloaded zip or folder (any nesting depth)."""
    path = Path(path)
    name = path.stem if path.is_file() else path.name
    name = re.sub(r"^LIB_", "", name)
    if path.is_file():
        if not zipfile.is_zipfile(path):
            raise PackageError(f"{path.name} is not a zip file")
        with zipfile.ZipFile(path) as zf:
            members = [i.filename for i in zf.infolist() if not i.is_dir()]
            return _classify(Package(path, name, True), members, zf.read)
    if path.is_dir():
        members = []
        for p in path.rglob("*"):
            if p.is_file():
                members.append(p.relative_to(path).as_posix())
                if len(members) > MAX_FOLDER_FILES:
                    raise PackageError(f"{path} contains too many files; select the component's own folder")
        # The user selected the KiCad sub-folder of a SamacSys download: pick up ../3D as well.
        if not any(m.lower().endswith(MODEL_EXTS) for m in members) and (path.parent / "3D").is_dir():
            members += [f"../3D/{p.name}" for p in (path.parent / "3D").iterdir() if p.is_file()]
        return _classify(Package(path, name, False), members, lambda rel: (path / rel).read_bytes())
    raise PackageError(f"{path} does not exist")


def _classify(pkg: Package, members: list[str], read: Callable[[str], bytes]) -> Package:
    legacy = []
    for rel in members:
        parts = rel.split("/")
        if any(p == "__MACOSX" or (p.startswith(".") and p != "..") for p in parts):
            continue
        low = rel.lower()
        if low.endswith(".kicad_sym"):
            pkg.symbols.append(rel)
        elif low.endswith(".kicad_mod"):
            pkg.footprints.append(rel)
        elif low.endswith(MODEL_EXTS):
            pkg.models.append(rel)
        elif low.endswith(".lib") and any("kicad" in p.lower() for p in parts[:-1]):
            legacy.append(rel)  # KiCad 5 symbol library (only used if there is no .kicad_sym)

    if not pkg.symbols:
        pkg.legacy_symbols = [r for r in legacy if read(r)[:200].lstrip().startswith(b"EESchema-LIBRARY")]

    # One footprint per name (some vendors ship the same footprint in several folders).
    seen, unique = set(), []
    for rel in pkg.footprints:
        if Path(rel).stem not in seen:
            seen.add(Path(rel).stem)
            unique.append(rel)
    pkg.footprints = unique

    for rel in pkg.symbols:
        try:
            pkg.symbol_names += _symbol_names_from_text(read(rel).decode("utf-8-sig", "replace"))
        except SexprError:
            pkg.symbol_names.append(f"<unreadable {Path(rel).name}>")
    for rel in pkg.legacy_symbols:
        text = read(rel).decode("utf-8", "replace")
        pkg.symbol_names += re.findall(r"^DEF\s+~?(\S+)", text, re.M)
    return pkg


def _materialize(pkg: Package, dest: Path) -> dict[str, Path]:
    """Map each relevant relative path of the package to a real file on disk."""
    wanted = pkg.symbols + pkg.legacy_symbols + pkg.footprints + pkg.models
    wanted += [str(Path(r).with_suffix(".dcm").as_posix()) for r in pkg.legacy_symbols]
    if not pkg.is_zip:
        return {rel: pkg.source / rel for rel in wanted if (pkg.source / rel).exists()}
    files = {}
    with zipfile.ZipFile(pkg.source) as zf:
        names = set(zf.namelist())
        for rel in wanted:
            if rel in names:
                files[rel] = Path(zf.extract(rel, dest))
    return files


# --------------------------------------------------------------------------- file edits

def symbol_blocks(text: str) -> tuple[int, list[tuple[str, str]], list[str]]:
    """Return (version, [(symbol name, symbol text)], other top-level item texts)."""
    lib = next(parse(text).children("kicad_symbol_lib"), None)
    if lib is None:
        raise PackageError("not a KiCad symbol library")
    version_node = lib.first("version")
    try:
        version = int(version_node.value(1)) if version_node else 0
    except (TypeError, ValueError):
        version = 0
    blocks, extras = [], []
    for node in lib.children():
        if node.head == "symbol":
            blocks.append((node.value(1), text[node.start:node.end]))
        elif node.head not in ("version", "generator", "generator_version"):
            extras.append(text[node.start:node.end])
    return version, blocks, extras


def set_footprint_field(block: str, lib_name: str, package_fps: list[str],
                        library_fps: set[str]) -> tuple[str, str | None]:
    """Point the symbol's Footprint field at lib_name:<footprint>. Returns (text, warning)."""
    node = next(parse(block).children(), None)
    prop = next((p for p in node.children("property") if p.value(1) == "Footprint"), None) if node else None
    if prop is None or len(prop.items) < 3:
        return block, "symbol has no Footprint field"
    atom = prop.items[2]
    current = atom.value
    bare = current.split(":", 1)[1] if ":" in current else current

    match = None
    for candidates in (package_fps, sorted(library_fps)):
        match = next((f for f in candidates if f == bare), None) or \
            next((f for f in candidates if f.lower() == bare.lower()), None)
        if match:
            break
    if match is None and len(package_fps) == 1:
        match = package_fps[0]
    if match is None:
        if current:
            return block, f"footprint '{current}' is not in the download; Footprint field left unchanged"
        return block, None
    return splice(block, [(atom.start, atom.end, quote(f"{lib_name}:{match}"))]), None


def _model_block(uri: str) -> str:
    return (f"\t(model {quote(uri)}\n"
            "\t\t(offset\n\t\t\t(xyz 0 0 0)\n\t\t)\n"
            "\t\t(scale\n\t\t\t(xyz 1 1 1)\n\t\t)\n"
            "\t\t(rotate\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t)\n")


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0].lower()


def link_models(fp_text: str, fp_name: str, models: dict[str, Path], models_dir: Path,
                hints: list[str]) -> tuple[str, list[Path], list[str]]:
    """Point the footprint's 3D model(s) at the copies in models_dir.

    models maps lower-case file name -> source path. Returns (text, models used, notes).
    """
    fp = next(parse(fp_text).children(), None)
    if fp is None:
        raise PackageError(f"footprint {fp_name} is empty")
    uri = lambda p: (models_dir / p.name).as_posix()
    by_preference = sorted(models.items(), key=lambda kv: not kv[0].endswith(STEP_EXTS))

    def resolve(ref: str) -> Path | None:
        base = re.split(r"[\\/]", ref)[-1].lower()
        if base in models:
            return models[base]
        hit = next((p for k, p in by_preference if _stem(k) == _stem(base)), None)
        if hit is None and len(models) == 1:
            hit = next(iter(models.values()))
        return hit

    edits, used, notes = [], [], []
    model_nodes = list(fp.children("model"))
    for node in model_nodes:
        if len(node.items) < 2:
            continue
        ref = node.value(1) or ""
        src = resolve(ref)
        if src is None:
            notes.append(f"{fp_name}: 3D model '{ref}' is not in the download; left unchanged")
            continue
        edits.append((node.items[1].start, node.items[1].end, quote(uri(src))))
        used.append(src)

    if not model_nodes and models:
        src = None
        for hint in [fp_name, *hints]:
            src = next((p for k, p in by_preference if _stem(k) == hint.lower()), None)
            if src:
                break
        steps = [p for k, p in by_preference if k.endswith(STEP_EXTS)]
        if src is None and len(steps) == 1:
            src = steps[0]
        if src is None and len(models) == 1:
            src = next(iter(models.values()))
        if src is None:
            notes.append(f"{fp_name}: several 3D models in the download and none matches; no model linked")
        else:
            close = fp.end - 1
            prefix = "" if fp_text[:close].endswith("\n") else "\n"
            edits.append((close, close, prefix + _model_block(uri(src))))
            used.append(src)
            notes.append(f"{fp_name}: linked 3D model {src.name} (the download had no placement info; "
                         "check alignment in the 3D viewer)")
    return splice(fp_text, edits), used, notes


# --------------------------------------------------------------------------- target library

@dataclass
class TargetLibrary:
    name: str
    directory: Path

    @property
    def sym_path(self) -> Path:
        return self.directory / f"{self.name}.kicad_sym"

    @property
    def fp_dir(self) -> Path:
        return self.directory / f"{self.name}.pretty"

    @property
    def models_dir(self) -> Path:
        return self.directory / f"{self.name}.3dshapes"

    def existing_footprints(self) -> set[str]:
        return {p.stem for p in self.fp_dir.glob("*.kicad_mod")} if self.fp_dir.is_dir() else set()


@dataclass
class ImportResult:
    package: Package
    actions: list[tuple[str, str, str]] = field(default_factory=list)  # (kind, name, what happened)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


class Importer:
    def __init__(self, target: TargetLibrary, cli: KiCadCli | None, config_dir: Path | None,
                 overwrite: bool = True, register: bool = True, log: Callable[[str], None] = print):
        self.target = target
        self.cli = cli
        self.config_dir = Path(config_dir) if config_dir else None
        self.overwrite = overwrite
        self.register = register
        self.log = log

    # ---- checks before touching anything

    def _tables(self) -> list[tuple[LibTable, str]]:
        if not self.config_dir:
            return []
        return [(LibTable(self.config_dir / "sym-lib-table"), self.target.sym_path.as_posix()),
                (LibTable(self.config_dir / "fp-lib-table"), self.target.fp_dir.as_posix())]

    def problems(self) -> list[str]:
        problems = []
        if not valid_library_name(self.target.name):
            problems.append(f'"{self.target.name}" is not a valid library name '
                            "(use letters, digits, spaces, _ - . +)")
        if self.register:
            if not self.config_dir:
                problems.append("KiCad's configuration folder was not found; set it in Settings.")
            for table, uri in self._tables():
                try:
                    table.check(self.target.name, uri)
                except Exception as exc:  # conflict, missing or unreadable table
                    problems.append(str(exc))
        return problems

    # ---- main entry point

    def import_packages(self, packages: list[Package]) -> list[ImportResult]:
        problems = self.problems()
        if problems:
            raise PackageError("\n\n".join(problems))
        if self.cli is None:
            self.log("WARNING: kicad-cli not found. Files are copied without converting them to the "
                     "current KiCad format, so mixing old and new formats in one library may cause problems.")
        for d in (self.target.directory, self.target.fp_dir, self.target.models_dir):
            d.mkdir(parents=True, exist_ok=True)

        results, pending = [], []  # pending: (result, [(symbol name, text)])
        for pkg in packages:
            result = ImportResult(pkg)
            results.append(result)
            self.log(f"--- {pkg.name}")
            try:
                pending.append((result, self._import_package(pkg, result)))
            except (PackageError, CliError, SexprError, OSError, zipfile.BadZipFile) as exc:
                result.error = str(exc)
                self.log(f"ERROR: {exc}")

        if any(blocks for _, blocks in pending):
            try:
                self._merge_symbols(pending)
            except (PackageError, CliError, SexprError, OSError) as exc:
                for result, blocks in pending:
                    if blocks:
                        result.error = f"symbol library not updated: {exc}"
                self.log(f"ERROR: symbol library not updated: {exc}")

        if self.register and any(r.error is None for r in results):
            self._register()
        return results

    # ---- per package

    def _import_package(self, pkg: Package, result: ImportResult) -> list[tuple[str, str]]:
        if not pkg.importable:
            raise PackageError("no KiCad symbol or footprint files found")
        with tempfile.TemporaryDirectory(prefix="kci_") as tmp:
            tmp = Path(tmp)
            files = _materialize(pkg, tmp / "src")

            blocks: list[tuple[str, str]] = []
            for i, rel in enumerate(pkg.symbols or pkg.legacy_symbols):
                text = self._load_symbol_file(files[rel], tmp / f"sym{i}", legacy=not pkg.symbols)
                blocks += symbol_blocks(text)[1]

            footprints = self._load_footprints([files[r] for r in pkg.footprints if r in files], tmp)
            models = {Path(r).name.lower(): files[r] for r in pkg.models if r in files}

            hints = [n for n, _ in blocks] + [pkg.name]
            used_models: dict[str, Path] = {}
            for fp_name in list(footprints):
                text, used, notes = link_models(footprints[fp_name], fp_name, models,
                                                self.target.models_dir, hints)
                footprints[fp_name] = text
                used_models.update({p.name: p for p in used})
                result.warnings += notes

            library_fps = self.target.existing_footprints()
            fixed = []
            for name, block in blocks:
                block, warning = set_footprint_field(block, self.target.name, list(footprints), library_fps)
                if warning:
                    result.warnings.append(f"{name}: {warning}")
                fixed.append((name, block))

            for name, src in used_models.items():
                dest = self.target.models_dir / name
                result.actions.append(("3D model", name, self._write(dest, src_file=src)))
            for fp_name, text in footprints.items():
                dest = self.target.fp_dir / f"{fp_name}.kicad_mod"
                result.actions.append(("footprint", fp_name, self._write(dest, text=text)))

        for kind, name, action in result.actions:
            self.log(f"{kind} {name}: {action}")
        for w in result.warnings:
            self.log(f"note: {w}")
        return fixed

    def _write(self, dest: Path, text: str | None = None, src_file: Path | None = None) -> str:
        existed = dest.exists()
        if existed and not self.overwrite:
            return "kept existing"
        if src_file is not None:
            shutil.copyfile(src_file, dest)
        else:
            atomic_write(dest, text)
        return "replaced" if existed else "added"

    def _load_symbol_file(self, path: Path, work: Path, legacy: bool) -> str:
        work.mkdir(parents=True)
        src = work / ("input.lib" if legacy else "input.kicad_sym")
        shutil.copyfile(path, src)
        if legacy and path.with_suffix(".dcm").exists():
            shutil.copyfile(path.with_suffix(".dcm"), work / "input.dcm")
        if self.cli:
            out = work / "upgraded.kicad_sym"
            self.cli.upgrade_symbols(src, out)
            return read_text(out)
        if legacy:
            raise PackageError("only an old KiCad 5 symbol (.lib) was found; converting it needs kicad-cli")
        return read_text(src)

    def _load_footprints(self, paths: list[Path], tmp: Path) -> dict[str, str]:
        if not paths:
            return {}
        src_dir = tmp / "fp_in.pretty"
        src_dir.mkdir()
        for p in paths:
            shutil.copyfile(p, src_dir / p.name)
        if not self.cli:
            return {p.stem: read_text(p) for p in src_dir.glob("*.kicad_mod")}
        out_dir = tmp / "fp_out.pretty"
        self.cli.upgrade_footprints(src_dir, out_dir)
        result = {p.stem: read_text(p) for p in out_dir.glob("*.kicad_mod")}
        missing = {p.stem for p in paths} - set(result)
        if missing:
            raise PackageError(f"KiCad could not convert footprint(s): {', '.join(sorted(missing))}")
        return result

    # ---- symbol library merge

    def _merge_symbols(self, pending: list[tuple[ImportResult, list[tuple[str, str]]]]) -> None:
        lib_path = self.target.sym_path
        version, existing, extras = DEFAULT_SYMBOL_VERSION, [], []
        with tempfile.TemporaryDirectory(prefix="kci_merge_") as tmp:
            tmp = Path(tmp)
            if lib_path.exists():
                text = read_text(lib_path)
                if self.cli:  # bring the existing library to the current format before mixing
                    shutil.copyfile(lib_path, tmp / "existing.kicad_sym")
                    self.cli.upgrade_symbols(tmp / "existing.kicad_sym", tmp / "existing_up.kicad_sym")
                    text = read_text(tmp / "existing_up.kicad_sym")
                version, existing, extras = symbol_blocks(text)
                version = version or DEFAULT_SYMBOL_VERSION

            index = {name: i for i, (name, _) in enumerate(existing)}
            for result, blocks in pending:
                symbol_actions = []
                for name, block in blocks:
                    if name in index:
                        if self.overwrite:
                            existing[index[name]] = (name, block)
                            action = "replaced"
                        else:
                            action = "kept existing"
                    else:
                        index[name] = len(existing)
                        existing.append((name, block))
                        action = "added"
                    symbol_actions.append(("symbol", name, action))
                    self.log(f"symbol {name}: {action}")
                result.actions[:0] = symbol_actions

            lines = ["(kicad_symbol_lib", f"\t(version {version})",
                     '\t(generator "kicad_component_importer")']
            lines += ["\t" + e for e in extras] + ["\t" + b for _, b in existing] + [")"]
            merged = "\n".join(lines) + "\n"

            if self.cli:  # validate and normalise with KiCad itself before touching the real file
                (tmp / "merged.kicad_sym").write_text(merged, encoding="utf-8", newline="\n")
                self.cli.upgrade_symbols(tmp / "merged.kicad_sym", tmp / "final.kicad_sym")
                merged = read_text(tmp / "final.kicad_sym")
                if len(symbol_blocks(merged)[1]) != len(existing):
                    raise PackageError("validation failed: symbol count changed while saving")

        if lib_path.exists():
            shutil.copy2(lib_path, lib_path.with_name(lib_path.name + ".bak"))
        atomic_write(lib_path, merged)
        self.log(f"Symbol library saved: {lib_path} ({len(existing)} symbols)")

    # ---- registration in KiCad

    def _register(self) -> None:
        added = False
        descr = "Parts imported by KiCad Component Importer"
        for table, uri in self._tables():
            try:
                if table.ensure(self.target.name, uri, descr):
                    added = True
                    self.log(f"Registered library '{self.target.name}' in {table.path}")
            except Exception as exc:
                self.log(f"ERROR: could not register library in {table.path.name}: {exc}")
        if added and kicad_running():
            self.log("KiCad is running: restart it so the new library shows up. Until then, "
                     "do not change libraries in KiCad's Manage Libraries dialog, or it may "
                     "overwrite the new entry.")


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(path)  # noqa: S606 - opening a folder for the user
    else:
        import subprocess
        import sys
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
