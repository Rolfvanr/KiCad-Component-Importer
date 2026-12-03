# KiCad Component Importer

An open-source replacement for SamacSys Library Loader that works only with KiCad. Select a downloaded
component zip or folder and it puts the symbol, footprint and 3D model into one KiCad library.

It works with downloads from:

- **SamacSys / Component Search Engine / Mouser / RS** (`LIB_2N7002P.zip`, or the extracted
  `LIB_2N7002P\2N7002P\KiCad` + `3D` folders). You can select the zip, the top folder or the inner folder.
- **SnapEDA**, and other flat zips with `.kicad_sym`, `.kicad_mod` and `.step` side by side.
- **Ultra Librarian** and similar layouts. The tool searches the whole package for KiCad files, so
  the folder layout does not matter.

## Requirements

- Python 3.9+ with tkinter (included in the standard Windows installer)
- KiCad 7, 8 or 9. Its `kicad-cli` is found automatically and converts old files to the current format.

## Usage

Double-click **`KiCad Component Importer.pyw`**, or drag one or more zips or folders onto it.

1. Use **Add zip files…** or **Add folder…**. Each download is listed with the symbols, footprints and 3D
   models found in it.
2. Click **Import into KiCad**.
3. In KiCad, the parts appear in the library (default name `ImportedParts`). The Footprint field and 3D
   model are already set.

### Auto-import new downloads

Turn on **Auto-import new downloads** and leave the window open. Every component zip that finishes
downloading into the watched folder (default: your Downloads folder, change it with **Change folder**)
is imported automatically.

- It only runs while the app is open. Zips that are already in the folder when watching starts are
  never touched, so downloads from while the app was closed are not imported automatically.
- A zip is picked up only once the browser has finished writing it. Zips without KiCad files (any other
  download) are ignored and do not appear in the list.
- The switch setting is remembered, so watching resumes the next time you open the app.

The first import adds the library to KiCad's global library tables. If KiCad is running at that
moment, restart it once. Later imports only change the library files.

**Settings…** lets you change the library name and folder. To keep adding to an existing library
(for example the `SamacSys_Parts` library Library Loader created), click
*Use an existing library* and select its `.kicad_sym`. **Settings** also has a light/dark theme
option; by default it follows the Windows setting.

### Command line

```
python -m kicad_component_importer --cli LIB_2N7002P.zip BAS40-7-F.zip
python -m kicad_component_importer --cli --dry-run some_folder      # only show what was found
python -m kicad_component_importer --help
```

## What it does

For each download:

1. Finds every `.kicad_sym`, `.kicad_mod` and `.step/.stp/.wrl` file inside it, at any depth. It uses a
   KiCad 5 `.lib` only when no `.kicad_sym` exists.
2. Converts symbols and footprints to the current KiCad format with `kicad-cli`. This converts
   SamacSys's inch-based 3D offsets correctly.
3. Changes each symbol's **Footprint** field to `<Library>:<footprint>`.
4. Copies the 3D model into `<Library>.3dshapes` and points the footprint at it, keeping the vendor's
   placement. If the footprint has no model link (SnapEDA), the tool adds one with zero offset. Check those in
   the 3D viewer; the log lists them.
5. Merges the symbols into `<Library>.kicad_sym`. A part with the same name is replaced, unless
   *Replace parts that already exist* is unchecked. KiCad checks the merged file before it replaces the
   real one, and the previous version is kept as `<Library>.kicad_sym.bak`.

Library layout (the same layout Library Loader uses):

```
<folder>/
  <Library>.kicad_sym
  <Library>.pretty/      footprints
  <Library>.3dshapes/    3D models (footprints point at them with absolute paths)
```

Before the tool changes `sym-lib-table` or `fp-lib-table`, it copies the current file to
`*.bak-importer` and keeps its line-ending style. It refuses to import when a library with the same
name already points somewhere else.

## Notes

- 3D model paths are absolute, as with Library Loader. If you move the library folder, re-import the
  parts or fix the paths.
- Footprints with generic IPC names (for example `SOIC127P600X175-8N`) are shared between parts.
  Importing a new part with such a footprint replaces the existing one. The geometry is the same; the
  3D model then belongs to the newest part.

## Tests

```
python -m unittest discover -s tests
```
