"""All settings in one place. Secrets only ever come from environment variables."""
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

POLICY_DIR = ROOT / "policies"
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))

# The store runs on a fixed date, so "18 days since delivery" gives the same
# answer today, next month, and in every eval run.
STORE_DATE = date(2026, 12, 30)

MAX_AGENT_STEPS = 6        # hard cap on LLM calls for one user message
MAX_PAY_ATTEMPTS = 3       # PAY-08 section 2
BACKOFF_SECONDS = float(os.getenv("BACKOFF_SECONDS", "0.3"))  # waits 0.3s, then 0.6s
LEASE_SECONDS = float(os.getenv("LEASE_SECONDS", "6"))  # after this, a stuck refund is recovered
MAX_SANDBOXES = 300        # one database file per visitor; oldest are removed first
MAX_MESSAGES_PER_SANDBOX = 60
