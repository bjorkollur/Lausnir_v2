"""Fetch and import the committee rulings and the EU court judgments from urlausnir.is. Never part of the regular update.

Runs, in order:
  1. the list of each body in import_urlausnir.BODIES, and of the smaller bodies that come from nowhere else
     (import_urlausnir_smaerri.BODIES), and the texts not yet on disk
     (two seconds between requests; a list each and nothing more when nothing is new)
  2. import_urlausnir.py and import_urlausnir_smaerri.py

Cases that come from a committee's own site (the later ones, see BODIES) are neither fetched nor imported.
The search is refreshed by update_all.py after every source, so run this through it, by name:
    uv run --env-file .env python scripts/update_all.py --only urlausnir
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.database.connection import init_db  # noqa: E402
from scripts import import_urlausnir, import_urlausnir_smaerri  # noqa: E402
from scripts.fetch_urlausnir import Api, fetch_list, fetch_texts, only_one  # noqa: E402


def fetch(api: Api, root: Path) -> None:
    for source, bodies in import_urlausnir.BODIES.items():
        for body in bodies.numbers:
            rows = import_urlausnir.wanted(fetch_list(api, root, body), source)
            fetch_texts(api, root, [(body, int(r["merkimidi_id"])) for r in rows])
    for body, target in import_urlausnir_smaerri.BODIES.items():
        if not target.compare:
            fetch_texts(api, root, [(body, int(r["merkimidi_id"])) for r in fetch_list(api, root, body)])


async def import_all() -> None:
    await init_db()
    for source in import_urlausnir.BODIES:
        await import_urlausnir.run(source, dry_run=False, workers=5)
    await import_urlausnir_smaerri.run([], dry_run=False)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs addresses, key included
    root = Path(os.environ["DATA_DIR"]) / "raw" / "urlausnir"
    with only_one(root):
        fetch(Api(os.environ["URLAUSNIR_API_KEY"]), root)
    asyncio.run(import_all())


if __name__ == "__main__":
    main()
