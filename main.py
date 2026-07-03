"""Entry point. Usage examples are in the README (or run: python main.py --help)."""

import sys

# Load .env if python-dotenv is available (keys can also come from real env vars).
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from bot.logging_conf import setup_logging
from bot.cli import run

if __name__ == "__main__":
    setup_logging()
    sys.exit(run())
