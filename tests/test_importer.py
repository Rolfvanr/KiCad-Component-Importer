"""Run with:  python -m unittest discover -s tests

Uses small synthetic packages modelled on real SamacSys and SnapEDA downloads.
The end-to-end tests run once without kicad-cli and, if KiCad is installed, once with it.
Nothing outside a temporary folder is touched.
"""
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kicad_component_importer.importer import (  # noqa: E402
    Importer, TargetLibrary, link_models, scan_package, set_footprint_field, symbol_blocks)
from kicad_component_importer.kicad_env import KiCadCli, LibTable, LibTableConflict, find_kicad_cli  # noqa: E402
from kicad_component_importer.sexpr import parse, quote, unquote  # noqa: E402

SAMACSYS_SYM = """(kicad_symbol_lib (version 20211014) (generator SamacSys_ECAD_Model)
  (symbol "2N7002P" (in_bom yes) (on_board yes) (pin_names hide)
    (property "Reference" "Q" (at 11.43 3.81 0)
      (effects (font (size 1.27 1.27)) (justify left top))
    )
    (property "Value" "2N7002P" (at 11.43 1.27 0)
      (effects (font (size 1.27 1.27)) (justify left top))
    )
    (property "Footprint" "SOT95P230X110-3N" (at 11.43 -98.73 0)
      (effects (font (size 1.27 1.27)) (justify left top) hide)
    )
    (property "Datasheet" "" (at 11.43 -198.73 0)
      (effects (font (size 1.27 1.27)) (justify left top) hide)
    )
    (pin passive line (at 0 0 0) (length 2.54)
      (name "G" (effects (font (size 1.27 1.27))))
      (number "1" (effects (font (size 1.27 1.27))))
    )
  )
)
"""

SAMACSYS_MOD = """(module "SOT95P230X110-3N" (layer F.Cu)
  (descr "SOT95P230X110-3N")
  (attr smd)
  (fp_text reference Q** (at -3.4544 -2.54) (layer F.SilkS)
    (effects (font (size 1.27 1.27) (thickness 0.254)))
  )
  (fp_text value "SOT95P230X110-3N" (at -3.4544 -2.54) (layer F.SilkS) hide
    (effects (font (size 1.27 1.27) (thickness 0.254)))
  )
  (pad 1 smd rect (at -1.0922 -0.9398 90) (size 0.5334 1.1684) (layers F.Cu F.Paste F.Mask))
  (model 2N7002P.stp
    (at (xyz 0 -0.059055118110236 0.0039370079326817))
    (scale (xyz 1 1 1))
    (rotate (xyz -90 0 -180))
  )
)
"""

SNAPEDA_SYM = """
(kicad_symbol_lib (version 20211014) (generator kicad_symbol_editor)
  (symbol "BAS40-7-F" (pin_names (offset 1.016)) (in_bom yes) (on_board yes)
    (property "Reference" "D" (id 0) (at -5.08 2.54 0)
      (effects (font (size 1.27 1.27)) (justify bottom left))
    )
    (property "Value" "BAS40-7-F" (id 1) (at -5.08 -3.81 0)
      (effects (font (size 1.27 1.27)) (justify bottom left))
    )
    (property "Footprint" "BAS40-7-F:SOT91P240X110-3N" (id 2) (at 0 0 0)
      (effects (font (size 1.27 1.27)) (justify bottom) hide)
    )
    (property "Datasheet" "" (id 3) (at 0 0 0)
      (effects (font (size 1.27 1.27)) (justify bottom) hide)
    )
    (symbol "BAS40-7-F_0_0"
      (pin passive line (at -5.08 0.0 0) (length 2.54)
        (name "~" (effects (font (size 1.016 1.016))))
        (number "1" (effects (font (size 1.016 1.016))))
      )
    )
  )
)"""

SNAPEDA_MOD = """
(footprint SOT91P240X110-3N (layer F.Cu) (tedit 6B0DDE71)
  (attr smd)
  (fp_text reference REF** (at 0.37921 -2.82582 0) (layer F.SilkS)
    (effects (font (size 1.0 1.0) (thickness 0.15)))
  )
  (fp_text value SOT91P240X110-3N (at 8.21292 2.66617 0) (layer F.Fab)
    (effects (font (size 1.0 1.0) (thickness 0.15)))
  )
  (pad 1 smd roundrect (roundrect_rratio 0.25) (at -1.07 -0.915) (size 1.09 0.61) (layers F.Cu F.Mask F.Paste))
)"""

TABLE = '(sym_lib_table\r\n  (version 7)\r\n  (lib (name "Device")(type "KiCad")(uri "x.kicad_sym")(options "")(descr ""))\r\n)\r\n'


def make_samacsys_zip(path: Path):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("2N7002P/KiCad/2N7002P.kicad_sym", SAMACSYS_SYM)
        zf.writestr("2N7002P/KiCad/SOT95P230X110-3N.kicad_mod", SAMACSYS_MOD)
        zf.writestr("2N7002P/KiCad/2N7002P.lib", "EESchema-LIBRARY Version 2.3\n")
        zf.writestr("2N7002P/3D/2N7002P.stp", "ISO-10303-21;\nEND-ISO-10303-21;\n")
        zf.writestr("2N7002P/CADSTAR/2N7002P.lib", "not kicad")
        zf.writestr("2N7002P/Altium/Readme.html", "")


def make_snapeda_folder(path: Path):
    path.mkdir()
    (path / "BAS40-7-F.kicad_sym").write_text(SNAPEDA_SYM)
    (path / "SOT91P240X110-3N.kicad_mod").write_text(SNAPEDA_MOD)
    (path / "BAS40-7-F.step").write_text("ISO-10303-21;\nEND-ISO-10303-21;\n")
    (path / "how-to-import.htm").write_text("")


class SexprTests(unittest.TestCase):
    def test_parse_and_spans(self):
        text = '(a "x y" (b 1) (b 2))'
        root = parse(text)
        a = next(root.children())
        self.assertEqual(a.head, "a")
        self.assertEqual(a.value(1), "x y")
        self.assertEqual([b.value(1) for b in a.children("b")], ["1", "2"])
        self.assertEqual(text[a.start:a.end], text)

    def test_quote_roundtrip(self):
        s = 'C:\\path "quoted"'
        self.assertEqual(unquote(quote(s)), s)

    def test_unbalanced(self):
        with self.assertRaises(ValueError):
            parse("(a (b)")


class EditTests(unittest.TestCase):
    def test_footprint_field_bare_and_prefixed(self):
        for sym, fp in ((SAMACSYS_SYM, "SOT95P230X110-3N"), (SNAPEDA_SYM, "SOT91P240X110-3N")):
            _, blocks, _ = symbol_blocks(sym)
            text, warning = set_footprint_field(blocks[0][1], "MyLib", [fp], set())
            self.assertIsNone(warning)
            self.assertIn(f'"Footprint" "MyLib:{fp}"', text)

    def test_footprint_field_uses_existing_library_footprint(self):
        _, blocks, _ = symbol_blocks(SAMACSYS_SYM)
        text, warning = set_footprint_field(blocks[0][1], "MyLib", [], {"SOT95P230X110-3N"})
        self.assertIn('"MyLib:SOT95P230X110-3N"', text)

    def test_link_existing_model(self):
        models = {"2n7002p.stp": Path("/src/2N7002P.stp")}
        text, used, _ = link_models(SAMACSYS_MOD, "SOT95P230X110-3N", models, Path("/lib/X.3dshapes"), [])
        self.assertIn('(model "/lib/X.3dshapes/2N7002P.stp"', text)
        self.assertIn("(rotate (xyz -90 0 -180))", text)  # placement kept
        self.assertEqual(used, [Path("/src/2N7002P.stp")])

    def test_add_missing_model(self):
        models = {"bas40-7-f.step": Path("/src/BAS40-7-F.step")}
        text, used, notes = link_models(SNAPEDA_MOD, "SOT91P240X110-3N", models, Path("/lib/X.3dshapes"),
                                        ["BAS40-7-F"])
        self.assertIn('(model "/lib/X.3dshapes/BAS40-7-F.step"', text)
        parse(text)  # still valid
        self.assertTrue(notes)


class LibTableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.table = self.tmp / "sym-lib-table"
        self.table.write_bytes(TABLE.encode())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_add_once_and_keep_crlf(self):
        t = LibTable(self.table)
        self.assertTrue(t.ensure("Mine", "C:/libs/Mine.kicad_sym"))
        self.assertFalse(t.ensure("Mine", "C:/libs/Mine.kicad_sym"))
        raw = self.table.read_bytes()
        self.assertEqual(raw.count(b"\r\n"), raw.count(b"\n"))
        self.assertEqual(t.entries()["Mine"], "C:/libs/Mine.kicad_sym")

    def test_conflict(self):
        with self.assertRaises(LibTableConflict):
            LibTable(self.table).check("Device", "C:/other.kicad_sym")


class EndToEnd:
    """Mixed into the two concrete test classes below."""
    cli = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = self.tmp / "cfg"
        self.cfg.mkdir()
        (self.cfg / "sym-lib-table").write_text(TABLE.replace("\r\n", "\n"))
        (self.cfg / "fp-lib-table").write_text(TABLE.replace("sym_lib_table", "fp_lib_table").replace("\r\n", "\n"))
        make_samacsys_zip(self.tmp / "LIB_2N7002P.zip")
        make_snapeda_folder(self.tmp / "BAS40-7-F")
        self.target = TargetLibrary("TestLib", self.tmp / "lib")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_import(self, overwrite=True):
        pkgs = [scan_package(self.tmp / "LIB_2N7002P.zip"), scan_package(self.tmp / "BAS40-7-F")]
        return Importer(self.target, self.cli, self.cfg, overwrite=overwrite, log=lambda m: None).import_packages(pkgs)

    def test_scan(self):
        pkg = scan_package(self.tmp / "LIB_2N7002P.zip")
        self.assertEqual(pkg.name, "2N7002P")
        self.assertEqual(pkg.symbol_names, ["2N7002P"])
        self.assertEqual(pkg.footprint_names, ["SOT95P230X110-3N"])
        self.assertEqual(pkg.model_names, ["2N7002P.stp"])

    def test_import_and_reimport(self):
        results = self.run_import()
        self.assertEqual([r.error for r in results], [None, None])
        sym = self.target.sym_path.read_text()
        self.assertIn('"TestLib:SOT95P230X110-3N"', sym)
        self.assertIn('"TestLib:SOT91P240X110-3N"', sym)
        for fp in ("SOT95P230X110-3N", "SOT91P240X110-3N"):
            text = (self.target.fp_dir / f"{fp}.kicad_mod").read_text()
            self.assertIn(self.target.models_dir.as_posix(), text)
        self.assertTrue((self.target.models_dir / "2N7002P.stp").exists())
        self.assertTrue((self.target.models_dir / "BAS40-7-F.step").exists())
        self.assertIn("TestLib", LibTable(self.cfg / "sym-lib-table").entries())
        self.assertIn("TestLib", LibTable(self.cfg / "fp-lib-table").entries())

        results = self.run_import()  # second time: replaced, not duplicated
        self.assertIn(("symbol", "2N7002P", "replaced"), results[0].actions)
        self.assertEqual(len(symbol_blocks(self.target.sym_path.read_text())[1]), 2)
        self.assertEqual((self.cfg / "sym-lib-table").read_text().count('(name "TestLib")'), 1)

        results = self.run_import(overwrite=False)
        self.assertIn(("symbol", "2N7002P", "kept existing"), results[0].actions)


class EndToEndWithoutCli(EndToEnd, unittest.TestCase):
    cli = None


_CLI = find_kicad_cli()


@unittest.skipUnless(_CLI, "kicad-cli not installed")
class EndToEndWithCli(EndToEnd, unittest.TestCase):
    cli = KiCadCli(_CLI) if _CLI else None

    def test_old_formats_upgraded(self):
        self.run_import()
        self.assertIn("(version 2024", self.target.sym_path.read_text())
        fp = (self.target.fp_dir / "SOT95P230X110-3N.kicad_mod").read_text()
        self.assertTrue(fp.startswith('(footprint "SOT95P230X110-3N"'))
        self.assertIn("(xyz 0 -1.499999977 0.09999999999)", fp)  # inch offset converted to mm


if __name__ == "__main__":
    unittest.main()
