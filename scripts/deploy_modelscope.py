from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv
from modelscope_hub import HubApi


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
REPO_ID = "IPlayForCode/commerce-insight-analytics"
ENDPOINT = "https://modelscope.cn"
MS = ROOT / ".venv" / "Scripts" / "ms.exe"


def run_ms(*args: str) -> str:
    result = subprocess.run(
        [str(MS), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"ms command failed: {' '.join(args)}\n{result.stderr.strip()}"
        )
    return result.stdout


def main() -> None:
    load_dotenv(ENV_PATH)
    token = os.getenv("MODELSCOPE_API_KEY", "")
    if not token:
        raise RuntimeError("MODELSCOPE_API_KEY is missing from .env")
    os.environ["MODELSCOPE_API_TOKEN"] = token
    os.environ["MODELSCOPE_ENDPOINT"] = ENDPOINT

    api = HubApi(endpoint=ENDPOINT, token=token)
    api.login(token)
    print("uploading Studio files...")
    api.upload_folder(
        repo_id=REPO_ID,
        repo_type="studio",
        folder_path=ROOT,
        revision="master",
        commit_message="Deploy commerce analytics and forecasting system",
        ignore_patterns=[
            ".git/**",
            ".venv/**",
            "node_modules/**",
            "__pycache__/**",
            "**/__pycache__/**",
            ".pytest_cache/**",
            ".env",
            ".neon",
            ".ms_upload_cache",
            "data/raw/**",
            "data/uploads/**",
            "data/reports/**",
            "data/*.db",
            ".ms_upload_cache/**",
        ],
        sync_remote_repo=False,
        disable_tqdm=False,
    )

    secret_values = {
        "DATABASE_URL": os.getenv("DATABASE_URL", ""),
        "DEEPSEEK_API_KEY": os.getenv("DEEPSEEK_API_KEY", ""),
        "DEEPSEEK_BASE_URL": os.getenv(
            "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
        ),
        "DEEPSEEK_MODEL": os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        "DEMO_ACCESS_CODE": os.getenv(
            "PUBLIC_DEMO_ACCESS_CODE", "DEMO2026"
        ),
        "API_BASE_URL": "http://127.0.0.1:8010",
        "APP_ENV": "modelscope",
        "SEED_DEMO_DATA": "false",
        "RUN_RATE_LIMIT_PER_HOUR": os.getenv(
            "RUN_RATE_LIMIT_PER_HOUR", "20"
        ),
        "UPLOAD_RATE_LIMIT_PER_HOUR": os.getenv(
            "UPLOAD_RATE_LIMIT_PER_HOUR", "5"
        ),
    }
    missing = [key for key, value in secret_values.items() if not value]
    if missing:
        raise RuntimeError("Missing runtime secrets: " + ", ".join(missing))

    current = {item["key"] for item in api.list_secrets(REPO_ID)}
    for key, value in secret_values.items():
        if key in current:
            api.update_secret(REPO_ID, key, value)
        else:
            api.add_secret(REPO_ID, key, value)
        print(f"configured secret: {key}")

    run_ms(
        "settings",
        REPO_ID,
        "--repo-type",
        "studio",
        "display_name=电商经营数据分析与智能洞察",
        "visibility=public",
        "sdk_type=streamlit",
    )
    print("deploying Studio...")
    run_ms("deploy", REPO_ID, "--repo-type", "studio")
    print("deploy requested")


if __name__ == "__main__":
    sys.exit(main())

