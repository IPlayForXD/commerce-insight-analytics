from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import SessionLocal, init_db
from app.models import GenericDataset, GenericDatasetSnapshot
from app.services.generic_analytics import build_generic_snapshot
from app.services.generic_ingestion import load_generic_frame


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build cached analytics snapshots for uploaded datasets."
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    init_db()
    built = 0
    skipped = 0
    failed = 0
    with SessionLocal() as db:
        datasets = db.scalars(select(GenericDataset)).all()
        for dataset in datasets:
            existing = db.get(GenericDatasetSnapshot, dataset.id)
            if existing is not None and not args.force:
                skipped += 1
                continue
            try:
                frame = load_generic_frame(db, dataset)
                payload = build_generic_snapshot(db, dataset, frame)
                if existing is None:
                    db.add(
                        GenericDatasetSnapshot(
                            dataset_id=dataset.id,
                            payload_json=payload,
                        )
                    )
                else:
                    existing.payload_json = payload
                db.commit()
                built += 1
            except Exception:
                db.rollback()
                failed += 1
    print(
        f"Generic snapshots: built={built}, "
        f"skipped={skipped}, failed={failed}"
    )


if __name__ == "__main__":
    main()
