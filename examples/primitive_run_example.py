"""Offline, separate-process handoff. No model, network, account or job submission."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from unittest.mock import patch

from praisonai_tools import PrimitiveRunTool

# A single simulated signed-in shop. A real app resolves this from its session.
SHOP = "shop-7"
FIELDS = ("trials", "stockouts", "shortfall")


def simulate():
    """Estimate how often 300 units run out over 30 days of demand."""
    seed, trials, stockouts, shortfall = 41, 100_000, 0, 0
    for _ in range(trials):
        demand = 0
        for _ in range(30):
            seed = seed * 48271 % 2147483647
            demand += seed * 21 // 2147483647  # 0 to 20 units per day
        if demand > 300:
            stockouts += 1
            shortfall += demand - 300
    return {"trials": trials, "stockouts": stockouts, "shortfall": shortfall}


def demo(action: str, folder: Path, owner: str) -> dict:
    receipt = folder / "receipt.json"
    result = folder / "result.json"
    if action == "approve-local":
        folder.mkdir(mode=0o700)  # Never replace an existing approval.
        saved = {
            "owner": owner,
            "project_id": "prj_" + "1" * 32,
            "run_id": "run_" + token_hex(16),
            "version_id": "ver_" + "2" * 32,
        }
        receipt.write_text(json.dumps(saved), encoding="utf-8")
        return {"approved": "100000 local stock simulations, 300 units, 30 days"}

    saved = json.loads(receipt.read_text(encoding="utf-8"))
    if saved.pop("owner") != owner:
        raise PermissionError("No approved simulation for this shop")
    run = {"id": saved["run_id"], "versionId": saved["version_id"], "status": "queued"}
    if action == "work":
        if result.exists():
            raise FileExistsError("This simulation already has a result")
        run.update(
            status="succeeded", output=simulate(), finishedAt=datetime.now(timezone.utc).isoformat()
        )
        # Publish a closed file in one step. A second worker cannot replace it.
        with TemporaryDirectory(dir=folder) as staging:
            pending = Path(staging) / "result.json"
            with pending.open("x", encoding="utf-8") as file:
                json.dump(run, file)
            result.hardlink_to(pending)
        return {"saved": True}

    # Stand in for GET /v1/me and GET /v1/runs/{id} in this offline example.
    responses = {
        "me": {"projectId": saved["project_id"], "scopes": ["read"]},
        "runs/" + saved["run_id"]: json.loads(result.read_text(encoding="utf-8"))
        if result.exists()
        else run,
    }
    tool = PrimitiveRunTool(**saved, api_key="offline-placeholder", result_fields=FIELDS)
    with patch.object(tool, "_get", side_effect=responses.__getitem__):
        return tool.run()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["approve-local", "work", "check"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps(demo(args.action, args.folder, SHOP)))
