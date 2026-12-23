"""Weekly update of the regulation collection (reglugerðasafn).

Runs, in order, stopping at the first failure:
  1. fetch_reglugerdir.py sync   new regulations, the list in force, changed
                                 consolidations, new Stjórnartíðindi adverts, PDFs
                                 (~1 h: api.reglugerd.is is asked once per 5 s)
  2. import_reglugerdir.py       every regulation from disk (~2 min); repealed ones
                                 get in_force = false, changed text resets fts_is
  3. link_reglugerdir.py         amends / repeals / authorized_by, rebuilt
  4. backfill_cited_provisions.py --source reglugerdir

fts_is, passages and citations are refreshed by update_all.py after every source,
so run this through it:
    uv run python scripts/update_all.py --only reglugerdir
or on its own, followed by the backfills:
    uv run python scripts/sync_reglugerdir.py
    uv run python scripts/sync_reglugerdir.py --limit 20   # smoke test: at most 20 API requests for regulations
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).parent


def steps(limit: int | None) -> list[list[str]]:
    fetch = [str(SCRIPTS / "fetch_reglugerdir.py"), "sync"] + (["--limit", str(limit)] if limit else [])
    return [
        fetch,
        [str(SCRIPTS / "import_reglugerdir.py")],
        [str(SCRIPTS / "link_reglugerdir.py")],
        [str(SCRIPTS / "backfill_cited_provisions.py"), "--source", "reglugerdir"],
    ]


def main(limit: int | None) -> int:
    for cmd in steps(limit):
        print(f"▶ {' '.join(Path(c).name if i == 0 else c for i, c in enumerate(cmd))}", flush=True)
        rc = subprocess.run([sys.executable, *cmd]).returncode
        if rc != 0:
            print(f"✗ {Path(cmd[0]).name} exited {rc}; stopping", flush=True)
            return rc
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=None)
    sys.exit(main(ap.parse_args().limit))
