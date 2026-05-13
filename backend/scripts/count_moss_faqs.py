"""Find and delete duplicate FAQs in Moss + the backend DB.

Strategy:
  1. Fetch every doc in the Moss index (id + text).
  2. Group by normalized text — any group with size > 1 is a duplicate cluster.
  3. Keep one doc per cluster (the one with the lowest DB id, else the first
     returned by Moss) and delete the rest.
  4. For each doc to delete:
       - If the backend DB has a FAQ row pointing at it (moss_doc_id match),
         call DELETE /faqs/{id} — that endpoint already wipes both the row and
         the Moss doc atomically.
       - Otherwise it's an orphan Moss doc; remove it directly via MossService.

Reads BACKEND_URL and ADMIN_API_KEY from the repo-root .env.

Usage (from repo root):
    uv run python backend/scripts/count_moss_faqs.py            # dry run
    uv run python backend/scripts/count_moss_faqs.py --apply    # actually delete
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections import defaultdict
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.moss_service import get_moss_service  # noqa: E402


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        else:
            hash_idx = value.find(" #")
            if hash_idx != -1:
                value = value[:hash_idx].rstrip()
        os.environ.setdefault(key, value)


def normalize(text: str) -> str:
    return " ".join(text.split()).strip().lower()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete duplicates (default: dry run).",
    )
    args = parser.parse_args()

    load_dotenv(REPO_ROOT / ".env")
    backend_url = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")
    admin_key = os.environ.get("ADMIN_API_KEY")
    if not admin_key:
        print("ERROR: ADMIN_API_KEY missing from .env / environment", file=sys.stderr)
        return 2

    moss = get_moss_service()
    docs = await moss.list_all_docs()
    print(f"Fetched {len(docs)} doc(s) from Moss.")

    with httpx.Client(base_url=backend_url, timeout=120.0) as client:
        db_faqs = client.get("/faqs").raise_for_status().json()
        print(f"Fetched {len(db_faqs)} FAQ row(s) from backend.")

        # moss_doc_id -> {"id": int, "question": str}
        db_by_moss_id: dict[str, dict] = {
            f["moss_doc_id"]: f for f in db_faqs if f.get("moss_doc_id")
        }

        groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for doc_id, text in docs:
            groups[normalize(text)].append((doc_id, text))

        duplicate_groups = [g for g in groups.values() if len(g) > 1]
        if not duplicate_groups:
            print("No duplicates found. Nothing to do.")
            return 0

        total_to_delete = sum(len(g) - 1 for g in duplicate_groups)
        print(
            f"Found {len(duplicate_groups)} duplicate cluster(s) "
            f"covering {total_to_delete} extra doc(s).\n"
        )

        deleted_via_api = 0
        deleted_via_moss = 0
        failed: list[str] = []

        for group in duplicate_groups:
            # Prefer keeping the one tracked in DB with the smallest id (oldest).
            def sort_key(item: tuple[str, str]) -> tuple[int, int]:
                doc_id, _ = item
                row = db_by_moss_id.get(doc_id)
                return (0, row["id"]) if row else (1, 0)

            sorted_group = sorted(group, key=sort_key)
            keeper, *dupes = sorted_group
            preview = sorted_group[0][1].replace("\n", " ")[:80]
            print(f"cluster ({len(group)}x): {preview}")
            print(f"  keep: {keeper[0]}")

            for doc_id, _ in dupes:
                row = db_by_moss_id.get(doc_id)
                if row:
                    label = f"DB#{row['id']} moss={doc_id}"
                    if not args.apply:
                        print(f"  would delete via API: {label}")
                        continue
                    r = client.delete(
                        f"/faqs/{row['id']}", headers={"X-Admin-Key": admin_key}
                    )
                    if r.status_code in (204, 200):
                        deleted_via_api += 1
                        print(f"  deleted via API: {label}")
                    else:
                        msg = f"{label}: HTTP {r.status_code}: {r.text[:200]}"
                        failed.append(msg)
                        print(f"  FAIL {msg}")
                else:
                    label = f"orphan moss={doc_id}"
                    if not args.apply:
                        print(f"  would delete from Moss: {label}")
                        continue
                    try:
                        await moss.delete_doc(doc_id)
                        deleted_via_moss += 1
                        print(f"  deleted from Moss: {label}")
                    except Exception as e:  # noqa: BLE001
                        msg = f"{label}: {e}"
                        failed.append(msg)
                        print(f"  FAIL {msg}")

        mode = "APPLIED" if args.apply else "DRY RUN"
        print(
            f"\n{mode}. clusters={len(duplicate_groups)} "
            f"deleted_via_api={deleted_via_api} "
            f"deleted_via_moss={deleted_via_moss} "
            f"failed={len(failed)}"
        )
        if not args.apply:
            print("Re-run with --apply to actually delete.")
        if failed:
            print("\nFailures:")
            for m in failed:
                print(f"  {m}")
        return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
