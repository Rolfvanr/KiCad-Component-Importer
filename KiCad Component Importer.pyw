"""Double-click to open the importer, or drag zip files / folders onto this file."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kicad_component_importer.gui import main  # noqa: E402

main(sys.argv[1:])
