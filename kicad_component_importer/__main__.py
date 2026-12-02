"""Entry point: `python -m kicad_component_importer [paths]` opens the GUI,
`python -m kicad_component_importer --cli paths...` imports without one."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .importer import Importer, PackageError, scan_package
from .settings import Settings


def run_cli(args) -> int:
    s = Settings.load()
    if args.lib_name:
        s.library_name = args.lib_name
    if args.lib_dir:
        s.library_dir = args.lib_dir
    if args.kicad_config:
        s.kicad_config_dir = args.kicad_config
    if args.kicad_cli:
        s.kicad_cli = args.kicad_cli
    cli = None if args.no_kicad_cli else s.resolved_cli()
    target = s.target()
    print(f"Target library: {target.name} in {target.directory}")
    print(f"kicad-cli: {cli.exe if cli else 'not used'}")

    packages = []
    for p in args.paths:
        try:
            pkg = scan_package(p)
        except PackageError as exc:
            print(f"SKIP {p}: {exc}")
            continue
        print(f"{pkg.name}: symbols={pkg.symbol_names} footprints={pkg.footprint_names} "
              f"3D={pkg.model_names}")
        packages.append(pkg)
    if args.dry_run or not packages:
        return 0 if packages else 1

    importer = Importer(target, cli, s.resolved_config_dir(),
                        overwrite=not args.no_overwrite, register=not args.no_register)
    try:
        results = importer.import_packages(packages)
    except PackageError as exc:
        print(f"ERROR: {exc}")
        return 2
    failed = [r for r in results if r.error]
    print(f"\nImported {len(results) - len(failed)} of {len(results)} package(s).")
    return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kicad_component_importer",
                                 description="Import downloaded component zips/folders into a KiCad library.")
    ap.add_argument("paths", nargs="*", help="zip files or folders")
    ap.add_argument("--cli", action="store_true", help="import without opening the window")
    ap.add_argument("--dry-run", action="store_true", help="with --cli: only show what was found")
    ap.add_argument("--lib-name", help="library name (overrides settings)")
    ap.add_argument("--lib-dir", help="library folder (overrides settings)")
    ap.add_argument("--kicad-config", help="KiCad config folder with sym-lib-table / fp-lib-table")
    ap.add_argument("--kicad-cli", help="path to kicad-cli")
    ap.add_argument("--no-kicad-cli", action="store_true", help="copy files without converting them")
    ap.add_argument("--no-overwrite", action="store_true", help="keep parts that already exist")
    ap.add_argument("--no-register", action="store_true", help="do not edit KiCad's library tables")
    args = ap.parse_args(argv)
    if args.cli:
        return run_cli(args)
    from .gui import main as gui_main
    gui_main(args.paths)
    return 0


if __name__ == "__main__":
    sys.exit(main())
