"""Weekly update of the acts in Stjórnartíðindi, section A.

Runs, in order, stopping at the first failure:
  1. fetch_stjornartidindi.py text   this year's list and the text of new acts (one request per second)
  2. fetch_stjornartidindi.py pdf    their official PDFs
  3. import_stjornartidindi_web.py   the acts of this year and the last; only new and changed ones are written
  4. backfill_cited_provisions.py    --source stjornartidindi_a

fts_is, passages and citations are refreshed by update_all.py after every source, so run this through it:
    uv run --env-file .env python scripts/update_all.py --only stjornartidindi_a
"""
from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

SCRIPTS = Path(__file__).parent


def steps(today: date) -> list[list[str]]:
    return [["fetch_stjornartidindi.py", "text"], ["fetch_stjornartidindi.py", "pdf"],
            ["import_stjornartidindi_web.py", "--years", f"{today.year - 1}-{today.year}"],     # signed in December, out in January
            ["backfill_cited_provisions.py", "--source", "stjornartidindi_a"]]


def main() -> int:
    for name, *args in steps(date.today()):
        print(f"▶ {name} {' '.join(args)}", flush=True)
        rc = subprocess.run([sys.executable, str(SCRIPTS / name), *args]).returncode
        if rc != 0:
            print(f"✗ {name} exited {rc}; stopping", flush=True)
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
