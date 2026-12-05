"""Entry point for the packaged exe (PyInstaller) and for `python run.py`."""
import sys

from vrleaklogger.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
