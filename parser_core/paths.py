"""Where the app keeps its settings and state."""
import os
import shutil
import sys
from pathlib import Path

NAME = "TelegramParser"
OLD_CONFIG = Path("config.json")  # used by the terminal before the app appeared
OLD_STATE = Path("testdata/run/state.db")


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / NAME


def prepare(folder: Path, old_root: Path | None = None) -> None:
    """Creates the folder; on the developer's computer brings the terminal settings along."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if old_root is None:
        return
    for old, new in ((OLD_CONFIG, "config.json"), (OLD_STATE, "state.db")):
        if (old_root / old).exists() and not (folder / new).exists():
            shutil.copy2(old_root / old, folder / new)  # keeps the private file mode


def default(name: str, old: Path) -> Path:
    """The app's file once it exists, so the terminal and the app share one state."""
    new = data_dir() / name
    return new if new.exists() else old
