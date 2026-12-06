from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "raw" / "olist"
FILES = {
    "olist_orders_dataset.csv": "8133513ba3bcf576837c47aedd7fd81c5bb110fc",
    "olist_order_items_dataset.csv": "dbdec13793b96ea5c00441f70d129d471c29bfda",
    "olist_order_payments_dataset.csv": "b6c294a50fc1470abf2b8b09a33698c46eb6190d",
    "olist_order_reviews_dataset.csv": "2c32975b59dfa8335963fd4e94e3bebd60bd16f6",
    "olist_products_dataset.csv": "e5bd67eb7de63126b6b92aded29221303b124ed0",
    "olist_sellers_dataset.csv": "2569f1ebddc19018c38dd0ecf6386985ac96bc44",
    "olist_customers_dataset.csv": "1e7c3f923dede48035a8637dd28c357e154e5e75",
}


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    repo = "rama2990/GFP_RevoU"
    for filename, blob in FILES.items():
        target = OUTPUT / filename
        if target.is_file() and target.stat().st_size > 0:
            continue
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
                f"https://api.github.com/repos/{repo}/git/blobs/{blob}",
                "-o",
                str(target),
            ],
            check=True,
        )
    translation = OUTPUT / "product_category_name_translation.csv"
    if not translation.is_file() or translation.stat().st_size == 0:
        subprocess.run(
            [
                "curl",
                "-L",
                "--ssl-no-revoke",
                "--fail",
                "-H",
                "Accept: application/vnd.github.raw",
                f"https://api.github.com/repos/{repo}/contents/"
                "product_category_name_translation.csv?ref=main",
                "-o",
                str(translation),
            ],
            check=True,
        )
    print(f"Olist files ready in {OUTPUT}")


if __name__ == "__main__":
    main()

