"""Fetch rulings from the API of urlausnir.is (raw layer only).

    uv run --env-file .env python scripts/fetch_urlausnir.py --before 1999 --whole
    uv run --env-file .env python scripts/fetch_urlausnir.py --lists
    uv run --env-file .env python scripts/fetch_urlausnir.py --wanted missing.txt

Terms (https://urlausnir.is/api-adgangur/): a free key, at least one second between
requests, the key is used on our own machine only and never passed on. robots.txt asks for
two seconds, so two seconds it is. A lock file keeps two fetches from running at once.

The API leaves out every page that a ruling shares with its neighbour in the printed volume,
which can cost it the parties or the operative part. `bls_einfari_fremsta` and
`bls_einfari_seinasta` are 1 when the first and last page belong to the ruling alone;
--whole takes only the rulings where both are, whose text is complete.

--lists fetches the list of every body in the system. --wanted takes a file with one
"body id" pair per line, the rulings found missing from our own sources.

Written to {DATA_DIR}/raw/urlausnir/: `adilar.json`, and for each body `{body}/listi.json`,
`{body}/{id}.json` and `{body}/empty.txt`.
"""
import argparse
import fcntl
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

API = "https://urlausnir.is/api"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}
DELAY = 2.0
SUPREME_COURT = 409

log = logging.getLogger("fetch_urlausnir")


def is_whole(row: dict) -> bool:
    """True when no page of the ruling is shared with another ruling."""
    return row.get("bls_einfari_fremsta") == 1 and row.get("bls_einfari_seinasta") == 1


@contextmanager
def only_one(root: Path):
    """Hold the lock every fetch from urlausnir.is takes, so the site never sees two at once."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("urlausnir.is is already being fetched from; wait until that is finished") from None
        yield


class Api:
    def __init__(self, key: str):
        self.key = key
        self.http = httpx.Client(headers=HEADERS, timeout=90)
        self.last = 0.0

    def get(self, path: str, with_key: bool = False) -> dict:
        """One answer. The key is part of the address, so no address is ever logged or raised."""
        for attempt in range(5):
            time.sleep(max(0.0, self.last + DELAY - time.monotonic()))
            try:
                r = self.http.get(f"{API}/{path}/" + (f"key/{self.key}" if with_key else ""))
                status = r.status_code
                if status == 200:
                    return r.json()
            except (httpx.HTTPError, ValueError) as e:
                status = type(e).__name__
            finally:
                self.last = time.monotonic()
            if status in (401, 403, 429):
                raise SystemExit(f"{path}: refused with {status}; stopping, not retrying")
            log.warning("%s: %s, attempt %d", path, status, attempt + 1)
            time.sleep(30 * (attempt + 1))
        raise SystemExit(f"{path}: no answer after five attempts")


def fetch_list(api: Api, root: Path, body: int) -> list[dict]:
    listing = api.get(f"urlausnalisti/{body}")
    if not listing.get("listi"):
        raise SystemExit(f"the list of {body} came back empty; nothing written")
    (root / str(body)).mkdir(parents=True, exist_ok=True)
    (root / str(body) / "listi.json").write_text(json.dumps(listing, ensure_ascii=False),
                                                 encoding="utf-8")
    return listing["listi"]


def fetch_texts(api: Api, root: Path, wanted: list[tuple[int, int]]) -> None:
    """The text of each (body, id) not already on disk or known to be empty."""
    empty = {(int(f.parent.name), int(i)) for f in root.glob("*/empty.txt")
             for i in f.read_text().split()}
    todo = [(b, i) for b, i in wanted
            if (b, i) not in empty and not (root / str(b) / f"{i}.json").exists()]
    log.info("%d asked for, %d to fetch", len(wanted), len(todo))
    got = none = 0
    for n, (body, ident) in enumerate(todo, 1):
        answer = api.get(f"urlausnartexti/{ident}", with_key=True)
        text = (answer.get("færsla") or {}).get("texti_urlausnar") or ""
        folder = root / str(body)
        folder.mkdir(parents=True, exist_ok=True)
        if re.search(r"\w", text):
            part = folder / f"{ident}.json.part"
            part.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
            part.rename(folder / f"{ident}.json")
            got += 1
        else:
            with (folder / "empty.txt").open("a") as f:
                f.write(f"{ident}\n")
            none += 1
        if n % 250 == 0:
            log.info("%d/%d: %d texts, %d empty", n, len(todo), got, none)
    log.info("ALL DONE: %d texts, %d empty", got, none)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--body", type=int, default=SUPREME_COURT, help="adili_id in the API")
    ap.add_argument("--before", default="9999", help="only rulings dated before this")
    ap.add_argument("--whole", action="store_true", help="only rulings that share no page")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--lists", action="store_true", help="fetch the list of every body")
    ap.add_argument("--wanted", type=Path, help='file with one "body id" pair per line')
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs addresses, key included

    api = Api(os.environ["URLAUSNIR_API_KEY"])
    root = Path(os.environ["DATA_DIR"]) / "raw" / "urlausnir"
    with only_one(root):
        run(args, api, root)


def run(args: argparse.Namespace, api: Api, root: Path) -> None:
    if args.lists:
        bodies = api.get("urlausnaradilalisti")
        (root / "adilar.json").write_text(json.dumps(bodies, ensure_ascii=False),
                                          encoding="utf-8")
        for b in bodies["listi"]:
            rows = fetch_list(api, root, int(b["adili_id"]))
            log.info("%s: %d (the register says %s)", b["adili"], len(rows), b["fjoldi"])
        log.info("ALL DONE: %d lists", len(bodies["listi"]))
    elif args.wanted:
        pairs = [line.split()[:2] for line in args.wanted.read_text().splitlines() if line.strip()]
        fetch_texts(api, root, [(int(b), int(i)) for b, i in pairs][:args.limit])
    else:
        rows = [r for r in fetch_list(api, root, args.body)
                if r["dagsetning"] < args.before and (is_whole(r) or not args.whole)]
        fetch_texts(api, root, [(args.body, int(r["merkimidi_id"])) for r in rows][:args.limit])


if __name__ == "__main__":
    main()
