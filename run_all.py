"""One command from scratch:  uv run python run_all.py   (add --refresh-dts to re-download Treasury data)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from ptd.build import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
