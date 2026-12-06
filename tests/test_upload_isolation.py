from __future__ import annotations

import io
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.services.ingestion import OLIST_FILES
from tests.olist_factory import sample_tables


def _olist_zip() -> bytes:
    tables = sample_tables(days=21, orders_per_day=3)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for key, filename in OLIST_FILES.items():
            archive.writestr(
                filename,
                tables[key].to_csv(index=False).encode("utf-8"),
            )
    return buffer.getvalue()


def test_olist_zip_is_isolated_by_client_session() -> None:
    content = _olist_zip()
    owner_a = {"X-Client-Session": "olist-owner-a"}
    owner_b = {"X-Client-Session": "olist-owner-b"}

    with TestClient(app) as client:
        missing_owner = client.post(
            "/api/datasets/upload",
            files={"file": ("olist.zip", content, "application/zip")},
        )
        assert missing_owner.status_code == 400

        upload = client.post(
            "/api/datasets/upload",
            files={"file": ("olist.zip", content, "application/zip")},
            headers=owner_a,
        )
        assert upload.status_code == 200, upload.text
        payload = upload.json()
        assert payload["kind"] == "olist"
        dataset_id = payload["id"]

        datasets_a = client.get("/api/datasets", headers=owner_a).json()
        datasets_b = client.get("/api/datasets", headers=owner_b).json()
        assert dataset_id in {item["id"] for item in datasets_a}
        assert dataset_id not in {item["id"] for item in datasets_b}

        templates_b = client.get(
            "/api/templates",
            params={"dataset_id": dataset_id},
            headers=owner_b,
        )
        assert templates_b.status_code == 404

        run_b = client.post(
            "/api/runs",
            json={
                "dataset_id": dataset_id,
                "template_id": "quality_check",
            },
            headers=owner_b,
        )
        assert run_b.status_code == 404

        run_a = client.post(
            "/api/runs",
            json={
                "dataset_id": dataset_id,
                "template_id": "quality_check",
            },
            headers=owner_a,
        )
        assert run_a.status_code == 200, run_a.text
        run_payload = run_a.json()
        run_id = run_payload["run"]["id"]

        assert client.get(
            f"/api/runs/{run_id}", headers=owner_b
        ).status_code == 404
        assert client.get(
            f"/api/runs/{run_id}", headers=owner_a
        ).status_code == 200
        artifact_id = run_payload["artifacts"][0]["id"]
        assert client.get(
            f"/api/runs/{run_id}/artifacts/{artifact_id}",
            headers=owner_b,
        ).status_code == 404
        assert client.get(
            f"/api/runs/{run_id}/artifacts/{artifact_id}",
            headers=owner_a,
        ).status_code == 200
