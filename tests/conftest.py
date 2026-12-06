from __future__ import annotations

import os
import tempfile
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_DB = Path(tempfile.gettempdir()) / f"commerce_agent_test_{os.getpid()}.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["SEED_DEMO_DATA"] = "false"
os.environ["DEEPSEEK_API_KEY"] = ""
os.environ["DEMO_ACCESS_CODE"] = ""

