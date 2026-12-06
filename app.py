from __future__ import annotations

import os
import runpy
import socket
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
os.environ.setdefault("APP_ENV", "modelscope")
os.environ.setdefault("API_BASE_URL", "http://127.0.0.1:8010")
os.environ.setdefault("SEED_DEMO_DATA", "false")


def api_is_ready(host: str = "127.0.0.1", port: int = 8010) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        client.settimeout(0.5)
        return client.connect_ex((host, port)) == 0


if not api_is_ready():
    log_path = Path("/tmp/commerce_insight_api.log")
    log = log_path.open("ab")
    subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8010",
        ],
        cwd=ROOT,
        stdout=log,
        stderr=log,
        start_new_session=True,
    )
    for _ in range(60):
        if api_is_ready():
            break
        time.sleep(0.5)

runpy.run_path(str(ROOT / "app" / "ui.py"), run_name="__main__")

