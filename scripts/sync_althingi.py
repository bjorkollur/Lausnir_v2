"""Weekly update of Alþingi's preparatory works (lögskýringargögn).

Runs, in order, stopping at the first failure:
  1. fetch_a_deild.py            this year's acts in Stjórnartíðindi
  2. fetch_althingi.py --current the sitting parliament: new documents, unfinished bills
                                 again (~15 min: one request per 5 s)
  3. ocr_althingi.py             the scanned pages of the two newest parliaments
  4. import_althingi.py          new and changed documents of the same two
  5. fetch_althingi.py --adopted the adopted text of bills whose act number is not found
  6. import_althingi.py          again, now matching those by the adopted title
  7. link_althingi.py            bill -> act, opinion -> bill; rebuilt

fts_is and passages are refreshed by update_all.py after every source, so run this
through it:
    uv run python scripts/update_all.py --only logskyringargogn
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.fetch_althingi import CATALOG  # noqa: E402

SCRIPTS = Path(__file__).parent


def steps() -> list[list[str]]:
    return [["fetch_a_deild.py"], ["fetch_althingi.py", "--current"], ["ocr_althingi.py"], ["import_althingi.py"],
            ["fetch_althingi.py", "--adopted"], ["import_althingi.py"], ["link_althingi.py"]]


def main() -> int:
    for name, *args in steps():
        if name in ("ocr_althingi.py", "import_althingi.py"):        # after the fetch, which may have opened a new parliament
            newest = sorted((int(p.stem) for p in (CATALOG / "skjol").glob("*.xml")), reverse=True)[:2]
            args = ["--lthing", *map(str, newest)]
        print(f"▶ {name} {' '.join(args)}", flush=True)
        rc = subprocess.run([sys.executable, str(SCRIPTS / name), *args]).returncode
        if rc != 0:
            print(f"✗ {name} exited {rc}; stopping", flush=True)
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
