from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
GH = Path(r"C:\Program Files\GitHub CLI\gh.exe")
OWNER = "IPlayForXD"
REPO = "commerce-insight-analytics"
BRANCH = "main"


def gh_api(
    method: str,
    endpoint: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    command = [
        str(GH),
        "api",
        "--method",
        method,
        endpoint,
        "-H",
        "Accept: application/vnd.github+json",
        "-H",
        "X-GitHub-Api-Version: 2022-11-28",
    ]
    input_text = None
    if payload is not None:
        command.extend(["--input", "-"])
        input_text = json.dumps(payload)
    result = subprocess.run(
        command,
        cwd=ROOT,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"gh api failed ({method} {endpoint}): {result.stderr.strip()}"
        )
    return json.loads(result.stdout)


def main() -> None:
    try:
        head = gh_api(
            "GET",
            f"/repos/{OWNER}/{REPO}/git/ref/heads/{BRANCH}",
        )
        parent_sha = head["object"]["sha"]
    except RuntimeError:
        readme = (ROOT / "README.md").read_bytes()
        gh_api(
            "PUT",
            f"/repos/{OWNER}/{REPO}/contents/README.md",
            {
                "message": "Initialize repository",
                "content": base64.b64encode(readme).decode("ascii"),
                "branch": BRANCH,
            },
        )
        head = gh_api(
            "GET",
            f"/repos/{OWNER}/{REPO}/git/ref/heads/{BRANCH}",
        )
        parent_sha = head["object"]["sha"]

    files = subprocess.check_output(
        ["git", "ls-files"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    tree_entries = []
    for index, relative in enumerate(files, start=1):
        content = (ROOT / relative).read_bytes()
        blob = gh_api(
            "POST",
            f"/repos/{OWNER}/{REPO}/git/blobs",
            {
                "content": base64.b64encode(content).decode("ascii"),
                "encoding": "base64",
            },
        )
        tree_entries.append(
            {
                "path": relative.replace("\\", "/"),
                "mode": "100644",
                "type": "blob",
                "sha": blob["sha"],
            }
        )
        if index % 10 == 0:
            print(f"uploaded {index}/{len(files)} blobs")

    tree = gh_api(
        "POST",
        f"/repos/{OWNER}/{REPO}/git/trees",
        {"tree": tree_entries},
    )
    commit = gh_api(
        "POST",
        f"/repos/{OWNER}/{REPO}/git/commits",
        {
            "message": "Publish commerce analytics and forecasting system",
            "tree": tree["sha"],
            "parents": [parent_sha],
        },
    )
    gh_api(
        "PATCH",
        f"/repos/{OWNER}/{REPO}/git/refs/heads/{BRANCH}",
        {"sha": commit["sha"], "force": True},
    )
    print(
        json.dumps(
            {
                "repository": f"https://github.com/{OWNER}/{REPO}",
                "branch": BRANCH,
                "commit": commit["sha"],
                "files": len(files),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()

