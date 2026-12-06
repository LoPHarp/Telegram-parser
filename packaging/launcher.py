"""Entry point of the built program (PyInstaller needs a script, not `-m app`)."""
import sys

from app.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
