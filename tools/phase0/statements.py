"""The statement reader now lives in the product. These scripts measure that same code."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
from payments.parsers.pdf import *  # noqa: E402, F403
