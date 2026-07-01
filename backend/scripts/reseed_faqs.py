"""Wipe-and-reload all FAQs from the NZ Voice Agent Training Manual.

Reads BACKEND_URL and ADMIN_API_KEY straight from the repo-root .env (no shell
sourcing needed). Lists every FAQ via GET /faqs, deletes them one by one, then
POSTs each entry from `manual_faqs.FAQS`.

Usage (from repo root):
    uv run python backend/scripts/reseed_faqs.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from manual_faqs import FAQS  # type: ignore[import-not-found]  # noqa: E402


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
        # Strip surrounding quotes, then strip trailing inline `# comment`.
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        else:
            hash_idx = value.find(" #")
            if hash_idx != -1:
                value = value[:hash_idx].rstrip()
        os.environ.setdefault(key, value)


def main() -> int:
    load_dotenv(REPO_ROOT / ".env")

    backend_url = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")
    admin_key = os.environ.get("ADMIN_API_KEY")
    if not admin_key:
        print("ERROR: ADMIN_API_KEY missing from .env / environment", file=sys.stderr)
        return 2

    headers = {"X-Admin-Key": admin_key}

    # Generous per-request timeout: each /faqs POST computes an OpenAI embedding.
    with httpx.Client(base_url=backend_url, timeout=120.0) as client:
        print(f"Backend: {backend_url}")

        existing = client.get("/faqs").raise_for_status().json()
        print(f"Found {len(existing)} existing FAQ(s); deleting all...")

        deleted = 0
        for f in existing:
            r = client.delete(f"/faqs/{f['id']}", headers=headers)
            if r.status_code in (204, 200):
                deleted += 1
                print(f"  deleted [{f['id']}] {f['question'][:80]}")
            else:
                print(f"  FAIL delete [{f['id']}] HTTP {r.status_code}: {r.text[:200]}")
                return 1
        print(f"Deleted {deleted} FAQ(s).\n")

        print(f"Uploading {len(FAQS)} FAQ(s) from the manual...")
        created = 0
        failed: list[str] = []
        for code, question, answer in FAQS:
            try:
                r = client.post(
                    "/faqs",
                    headers=headers,
                    json={"question": question, "answer": answer},
                )
            except httpx.HTTPError as e:
                msg = f"{code}: transport error: {e}"
                print(f"  FAIL {msg}")
                failed.append(msg)
                continue

            if r.status_code == 201:
                created += 1
                print(f"  ok   [{code}] {question[:80]}")
            else:
                msg = f"{code}: HTTP {r.status_code}: {r.text[:200]}"
                print(f"  FAIL {msg}")
                failed.append(msg)

        print(
            f"\nDone. deleted={deleted} created={created} "
            f"failed={len(failed)} total_manual={len(FAQS)}"
        )
        if failed:
            print("\nFailures:")
            for m in failed:
                print(f"  {m}")
        return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
