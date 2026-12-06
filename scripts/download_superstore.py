from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "raw" / "superstore" / "SampleSuperstore.csv"
BLOB = "b3a8b0c159078f018f6744da4a1cb09828fec9f9"
REPO = "KarmanovaLidiia/superstore-sales-analysis"


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if OUTPUT.is_file() and OUTPUT.stat().st_size > 0:
        print(f"Superstore dataset already exists: {OUTPUT}")
        return
    subprocess.run(
        [
            "curl",
            "-L",
            "--ssl-no-revoke",
            "--fail",
            "--retry",
            "3",
            "-H",
            "Accept: application/vnd.github.raw",
            f"https://api.github.com/repos/{REPO}/git/blobs/{BLOB}",
            "-o",
            str(OUTPUT),
        ],
        check=True,
    )
    print(f"Superstore dataset ready: {OUTPUT}")


if __name__ == "__main__":
    main()

