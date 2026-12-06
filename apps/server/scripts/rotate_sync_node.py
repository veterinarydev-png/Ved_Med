from __future__ import annotations

import argparse
from pathlib import Path
import sys

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

from app.database import SessionLocal  # noqa: E402
from app.sync import rotate_sync_node_identity  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assign a distinct sync-node UUID to a cloned Vet med database."
    )
    parser.add_argument(
        "--confirm-node-split",
        action="store_true",
        help="Confirm this database is a separate node cloned from another Local/Cloud database.",
    )
    args = parser.parse_args()
    if not args.confirm_node_split:
        raise SystemExit("Refusing to rotate the node ID without --confirm-node-split.")

    with SessionLocal() as db:
        node_uid = rotate_sync_node_identity(db, confirmed=True)
        db.commit()
    print(f"New Vet med sync-node UUID: {node_uid}")


if __name__ == "__main__":
    main()
