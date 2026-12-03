"""User settings, stored as JSON in the per-user config folder."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .importer import TargetLibrary
from .kicad_env import KiCadCli, find_config_dir, find_kicad_cli


def settings_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "KiCadComponentImporter" / "settings.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / \
        "kicad-component-importer" / "settings.json"


@dataclass
class Settings:
    library_name: str = "ImportedParts"
    library_dir: str = str(Path.home() / "Documents" / "KiCad" / "ImportedParts")
    kicad_config_dir: str = ""   # empty = detect automatically
    kicad_cli: str = ""          # empty = detect automatically
    overwrite: bool = True
    last_dir: str = str(Path.home() / "Downloads")
    theme: str = "system"        # system, light or dark
    watch_enabled: bool = False  # auto-import new downloads while the app is open
    watch_dir: str = str(Path.home() / "Downloads")

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self) -> None:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def target(self) -> TargetLibrary:
        return TargetLibrary(self.library_name.strip(), Path(self.library_dir))

    def resolved_config_dir(self) -> Path | None:
        return Path(self.kicad_config_dir) if self.kicad_config_dir else find_config_dir()

    def resolved_cli(self) -> KiCadCli | None:
        exe = Path(self.kicad_cli) if self.kicad_cli else find_kicad_cli()
        return KiCadCli(exe) if exe and exe.exists() else None
