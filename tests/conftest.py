import os
import sys
from pathlib import Path

os.environ["BACKOFF_SECONDS"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from app.db import connect
from app.seed import seed


@pytest.fixture
def path(tmp_path):
    conn = connect(tmp_path / "t.db")
    seed(conn)
    conn.close()
    return tmp_path / "t.db"


@pytest.fixture
def conn(path):
    c = connect(path)
    yield c
    c.close()
