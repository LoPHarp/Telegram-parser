"""Draws the program's icon (the same as in the window) into packaging/icon.ico."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from app import icons  # noqa: E402

buffer = QBuffer()
buffer.open(QIODevice.WriteOnly)
icons.app_icon().pixmap(256, 256).toImage().save(buffer, "PNG")
target = Path(__file__).resolve().parent / "icon.ico"
from io import BytesIO  # noqa: E402

Image.open(BytesIO(bytes(buffer.data()))).save(
    target, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
print("icon:", target)
