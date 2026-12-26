"""Acts of Stjórnartíðindi, section A, as api.stjornartidindi.is has them: one advert, its text as HTML.

The website has carried the text since the end of 2005; for older adverts it has only the PDF (stjornartidindi.clip).
The HTML has been made in several ways through the years. Articles and chapters may be marked as headings, or be nothing
but the first line of a paragraph ("1. gr.<br/>"), and one act may have both. So everything is read as lines, and
the numbers tell which of them open an article. The result is the same Reading as from the scanned volumes.
"""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

import fitz
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from engine.processors.reglugerd_parser import build
from engine.processors import stjornartidindi as st
from engine.processors.stjornartidindi import _ITEM, _PREAMBLE, _in_place, _month, _runs, Reading, kind_of

_ARTICLE = re.compile(r"\[?(\d{1,3})(?:\.\s?|\s)[gh]r\.?(?:\s?([a-z])\b\.?)?\s*")
_RUN_ON = re.compile(r"(\d{1,3})\. gr\.\s?(?=[A-ZÁÐÉÍÓÚÝÞÆÖ„])(.+)", re.S)       # "1. gr. Við 3. mgr. laganna bætist …"
_CHAPTER = re.compile(r"([IVXLC]{1,7}\.\s?(?:KAFLI|[Kk]afli)\b\s?(?:[A-Z]\b)?)\W{0,2}\s*(.*)")
_PROVISIONAL = re.compile(r"\[?[ÁA]kv(?:æði|ÆÐI) (?:til|TIL) (?:bráðabirgða|BRÁÐABIRGÐA)\W*(?:[IVXL]{1,5}\.?)?", re.I)
_DATE_LINE = re.compile(r"\W*(?:Gj[öo]r[tð]|Gert|Gefið|(?:[^\W\d]+-,? (?:og )?)*[^\W\d]*ráðuneyti\w*|Reykjavík|Bessastöðum)\b[^\d]{0,60}\d{1,2}\.?\s?[^\W\d]{3,9}\.?\s(?:19|20)\d\d\W*(?:[^\d]{4,40}\.\s?(?:\(L\. ?S\.\))?)?", re.I)
_ON_TOP = re.compile(r"Sé munur á uppsetningu.*|(?:Nr\. ?)?\d{1,3}/\d{4}|\d{1,2}\. \w+ \d{4}\.?|LÖG\.?", re.S)
_NAME = re.compile(r"(?:[A-ZÁÐÉÍÓÚÝÞÆÖ][\w.\-]*\s?){2,6}")
_PUBLISHED = re.compile(r"\W*A[\s-]*deild\W{0,5}Útg[áa]fu?d\w*", re.I)
_APPENDIX = re.compile(r"\W{0,2}(?:[IVXLC\d]+\.\s*)?(?:viðauk[ia]r?|fylgiskj[aö]l)\b", re.I)
_QUOTES = re.compile(r"(?:svohljóðandi|orðast svo|orðist svo|hljóðar svo|þannig)\W*(?:\([^)]*\))?\W*$", re.I)
_REASONS = 250                  # longer than this, what comes before the first article is more than the enacting words
_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "table", "tr", "td", "th", "tbody", "ul", "ol", "li", "blockquote", "center", "body", "section", "dl", "dt", "dd"}


class Row(NamedTuple):
    text: str
    mark: str = ""              # "chapter" | "article" | "table" | "item" when the HTML says so
    name: str = ""              # the name of a marked chapter or article
    centred: bool = False
    stressed: bool = False      # all of it bold or italic


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\xa0", " ").replace("\xad", "")).strip()


def _centred(el: Tag) -> bool:
    said = (el.get("align") or "") + (el.get("style") or "")
    return el.name == "center" or "center" in said or "right" in said


def _table(el: Tag) -> str:
    rows = (" ".join(t for td in tr.find_all(["td", "th"]) if (t := _squash(td.get_text(" ")))) for tr in el.find_all("tr"))
    return "\n".join(r for r in rows if r)


_ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx")


def _markers(el: Tag) -> list[str]:
    """What the browser sets before each item of a list: "1.", "b.", "iv."."""
    out, n = [], int(el.get("start") or 1) - 1
    for item in el.find_all("li", recursive=False):
        n = int(item["value"]) if (item.get("value") or "").isdigit() else n + 1
        kind = el.get("type") or "1"
        if el.name == "ul":
            out.append("–")
        elif kind in ("a", "A") and 1 <= n <= 26:
            out.append(chr(ord(kind) + n - 1) + ".")
        elif kind in ("i", "I") and 1 <= n <= 20:
            out.append((_ROMAN[n - 1] if kind == "i" else _ROMAN[n - 1].upper()) + ".")
        else:
            out.append(f"{n}.")
    return out


def rows_of(html: str) -> list[Row]:
    """The lines of the text: a new one at every paragraph and every line break."""
    rows: list[Row] = []
    line: list[tuple[str, bool]] = []
    centre = [False]
    items: list[str] = []               # the lists we are in: the marker of the item, until it has been set

    def flush() -> None:
        text = re.sub(r"(?<=[a-zá-ö]:)(?=[A-ZÁÐÉÍÓÚÝÞÆÖ])", " ", _squash("".join(t for t, _ in line)))         # "<em>Próf:</em>Könnun"
        if text and items:
            rows.append(Row(" ".join([*(m for m in items if m), text]), "item"))
            items[:] = [""] * len(items)
        elif text:
            rows.append(Row(text, centred=centre[-1], stressed=bool(words := [s for t, s in line if re.search(r"\w", t)]) and all(words)))
        line.clear()

    def heading(el: Tag, name_class: str, mark: str) -> None:
        name = el.find(class_=name_class)
        said = _squash(name.get_text(" ")) if name else ""
        if name:
            name.extract()
        rows.append(Row(_squash(el.get_text(" ")), mark, said, True, True))

    def walk(el: Tag, stressed: bool) -> None:
        for child in list(el.children):
            if isinstance(child, NavigableString):
                if not isinstance(child, Comment):
                    line.append((str(child), stressed))
                continue
            classes = " ".join(child.get("class") or [])
            if child.name in ("script", "style"):
                continue
            if child.name == "br":
                flush()
            elif "chapter__title" in classes or "article__title" in classes:
                flush()
                what = "chapter" if "chapter__title" in classes else "article"
                heading(child, what + "__name", what)
            elif child.name == "table" and not _is_layout(child, classes):
                flush()
                if text := _table(child):
                    rows.append(Row(text, "table"))
            elif child.name in ("ol", "ul") and child.find("li", recursive=False):
                flush()
                markers = iter(_markers(child))
                for part in [c for c in child.children if isinstance(c, Tag)]:
                    items.append(next(markers) if part.name == "li" else "")
                    if part.name == "li":
                        walk(part, stressed)
                    else:                           # a list or a paragraph set between the items
                        holder = Tag(name="div")
                        holder.append(part)
                        walk(holder, stressed)
                    flush()
                    items.pop()
            elif child.name in _BLOCKS:
                flush()
                centre.append(centre[-1] or _centred(child) if child.name != "table" else False)
                walk(child, stressed)
                flush()
                centre.pop()
            else:
                walk(child, stressed or child.name in ("em", "i", "strong", "b"))

    walk(BeautifulSoup(html, "html.parser"), False)
    flush()
    return [r for r in rows if not (_PUBLISHED.match(r.text) and len(r.text) < 80)]


def _is_layout(table: Tag, classes: str) -> bool:
    return "layout" in classes and "layout--list" not in classes


def _number(row: Row) -> tuple[int, str | None] | None:
    m = _ARTICLE.match(row.text) if row.mark == "article" else _ARTICLE.fullmatch(row.text)
    return (int(m[1]), m[2]) if m and row.mark not in ("table", "item") else None


def _set_apart(rows: list[Row]) -> list[Row]:
    """An article whose text follows its number in the same line, when no other row can be that article."""
    alone = {n for r in rows if (n := _number(r))}
    out: list[Row] = []
    last = 0
    for row in rows:
        m = _RUN_ON.fullmatch(row.text) if not row.mark else None
        n = _number(row)
        if m and int(m[1]) == last + 1 and (last + 1, None) not in alone:
            last += 1
            name = m[2] if len(m[2]) < 80 and not re.search(r"\s\w+\s.*\s", m[2]) else ""
            out.append(Row(f"{last}. gr.", "article", name))
            if not name:
                out.append(row._replace(text=m[2]))
            continue
        if n and n[0] == last + 1:
            last += 1
        out.append(row)
    return out


def _signature(rows: list[Row]) -> int | None:
    """Where the signatures begin when no date stands above them: the names around the seal."""
    seal = next((i for i, r in enumerate(rows) if re.fullmatch(r"\W*L\. ?S\.\W*", r.text)), None)
    if seal is None:
        return next((i for i, r in enumerate(rows) if i > len(rows) - 5 and re.fullmatch(r"F\. ?h\. ?r\.", r.text)), None)
    while seal and _NAME.fullmatch(rows[seal - 1].text) and not rows[seal - 1].mark:
        seal -= 1
    return seal


def _articles(rows: list[Row]) -> set[int]:
    """Which rows open an article of the act itself; the others are quoted in an amendment ("8. gr. orðast svo:")."""
    seen = [(i, n) for i, r in enumerate(rows) if (n := _number(r))]
    last, out = 0, set()
    for k, (i, (nr, letter)) in enumerate(seen):
        if letter:
            follows = nr == last
        else:
            quoted = i and _QUOTES.search(rows[i - 1].text) and any(later[0] == nr and not later[1] for _, later in seen[k + 1:])
            ahead = any(later == (last + 1, None) for _, later in seen[k + 1:])
            follows = not quoted and (nr == last + 1 or (nr > last and not ahead and (rows[i].mark == "article" or nr <= last + 2)))
        if follows:
            out.add(i)
            last = nr
    return out


def _heads_chapter(text: str) -> re.Match | None:
    """"I. KAFLI Markmið.", but not "I. kafli laganna orðast svo:"."""
    m = _CHAPTER.fullmatch(text) if len(text) < 200 else None
    return m if m and not m[2][:1].islower() else None


def blocks_of(rows: list[Row]) -> tuple[list[dict], str | None]:
    """The blocks reglugerd_parser.build takes, and the enacting words."""
    articles = _articles(rows)
    first = next((i for i, r in enumerate(rows) if i in articles or r.mark == "chapter" or _heads_chapter(r.text)), len(rows))
    begin = next((i for i, r in enumerate(rows[:first]) if _PREAMBLE.search(r.text)), None)
    preamble = None
    if begin is not None and begin < 4:
        end = next((i + 1 for i in range(begin, first) if rows[i].text.endswith(":") and re.search(r"kunnug|samþykki", rows[i].text)), first)
        end = first if first < len(rows) else end
        said = " ".join(r.text for r in rows[begin:end])
        if len(said) <= _REASONS or re.search(r"kunnugt\W+Alþingi hefur (?:fallist|samþykkt)", said[:300]):
            preamble, rows, articles = said, rows[end:], {i - end for i in articles}

    blocks: list[dict] = []
    signed = dated = appendix = False
    sealed = None if any(len(r.text) < 150 and _DATE_LINE.fullmatch(r.text) for r in rows) else _signature(rows)
    waiting = ""                                    # "a." alone in its line
    for i, row in enumerate(rows):
        text, before = row.text, blocks[-1] if blocks else None
        if appendix or (signed and (_APPENDIX.match(text) or len(text) > 90 or row.mark)):
            appendix = True
            blocks.append({"kind": "appendix", "text": " ".join(x for x in (text, row.name) if x)})
            continue
        if signed or i == sealed or (len(text) < 150 and _DATE_LINE.fullmatch(text)) or (dated and row.centred and i not in articles):
            signed = True
            blocks.append({"kind": "sig", "text": text})
            continue
        if row.mark == "item":
            if before and before["kind"] == "text":
                before["text"] += "\n" + text
            else:
                blocks.append({"kind": "text", "text": text})
            continue
        if i in articles:
            nr, letter = _number(row)
            block: dict[str, Any] = {"kind": "article", "num": nr, "suffix": letter}
            if _DATE_LINE.fullmatch(row.name):      # the date line set as the name of the last article
                dated = True
                blocks.append({"kind": "sig", "text": row.name})
            ends = i + 1 in articles or i + 1 == len(rows) or rows[i + 1].mark == "chapter" or bool(_heads_chapter(rows[i + 1].text))
            if row.name and not dated and not (ends and len(row.name) > 40):
                block["title"] = row.name
            blocks.append(block)
            if row.name and not dated and "title" not in block:         # the whole article is set as its name
                blocks.append({"kind": "text", "text": row.name})
            continue
        if _PROVISIONAL.fullmatch(text) and row.mark != "table":
            blocks.append({"kind": "article", "num": None, "provisional": True, "label": text})
            continue
        chapter = _heads_chapter(text) if row.mark != "table" else None
        if row.mark == "chapter" or (chapter and (row.centred or not before or before["kind"] != "text" or not _QUOTES.search(before["text"]))):
            label, name = (chapter[1].strip(), chapter[2]) if chapter else (text, "")
            blocks.append({"kind": "chapter", "label": label, "title": " ".join(x for x in (name, row.name) if x)})
            continue
        article = next((b for b in reversed(blocks) if b["kind"] == "article"), {})
        if article.get("provisional") and re.fullmatch(r"[IVXL]{1,5}\.?", text):       # a clause of its own
            clauses = article.get("of") or article["label"].strip(" .:")
            if before is article and "of" not in article:
                blocks.pop()
            blocks.append({"kind": "article", "num": None, "provisional": True, "label": f"{clauses} {text}", "of": clauses})
            continue
        if row.stressed and before and before["kind"] == "chapter" and i + 1 < len(rows):
            before["title"] = f"{before['title']} {text}".strip()
            continue
        if row.stressed and before and before["kind"] == "article" and not before.get("title") and (not before.get("provisional") or "of" in before) and not row.mark:
            before["title"] = text
            continue
        if re.fullmatch(r"(?:\d{1,2}|[a-zá-ö]{1,2})[.)]", text):
            waiting = text
            continue
        text, waiting = f"{waiting} {text}".strip(), ""
        belongs = before and before["kind"] == "text" and (row.mark == "table" or _ITEM.match(text) or (articles and before["text"].endswith(":")))
        if belongs:
            before["text"] += "\n" + text
        else:
            blocks.append({"kind": "text", "text": text})
    return _in_place(blocks), preamble


def title_of(said: str) -> str:
    """"LÖG um próf." → "Lög um próf"."""
    said = _squash(said)
    m = re.match(r"((?:[A-ZÁÐÉÍÓÚÝÞÆÖ]{2,}\s?)+)(?=\s|\W|$)\s*(.*)", said)
    if m:
        said = f"{m[1].strip().capitalize()} {m[2]}".strip()
    said = re.sub(r"^(\w+) (?=\1\b)", "", said)
    return said if re.search(r"\b(?:o\.\s?fl|h\.?f|[a-z]\.[a-z])\.$", said) else said.rstrip(" .")


def _signed_on(advert: dict) -> date | None:
    said = (advert.get("signatureDate") or "")[:10]
    return date.fromisoformat(said) if said else None


def _date_in(line: str) -> date | None:
    m = re.search(r"(\d{1,2})\.?\s?([^\W\d]{3,9})\.?\s((?:19|20)\d\d)", line)
    month = _month(m[2]) if m else None
    try:
        return date(int(m[3]), month, int(m[1])) if month else None
    except ValueError:
        return None


def has_text(advert: dict) -> bool:
    return len(re.sub(r"<[^>]+>|\s+", "", (advert.get("document") or {}).get("html") or "")) >= 80


def _letters(s: str) -> str:
    return re.sub(r"\W", "", s).lower()


def _in_heading(advert: dict, pdf: Path | None) -> date | None:
    """The day in the heading of the gazette itself: "Nr. 32 30. apríl 2020"."""
    if pdf is None or not pdf.exists():
        return None
    with fitz.open(pdf) as doc:
        text = _squash(doc[0].get_text())
    m = re.search(rf"\bNr\. ?{advert['publicationNumber']['number']} (\d{{1,2}}\. ?[^\W\d]+ \d{{4}})", text)
    return _date_in(m[1]) if m else None


_ANNEX = re.compile(r"(?:(?:[IVX]+|\d+)\. ?)?(?:Fylgiskj[aö]l|Viðauk[ia])\b.{0,12}", re.I)
_RUNNING = re.compile(r"(?:Nr\. ?\d+)?\s?(?:\d{1,2}\. ?[^\W\d]+ \d{4})?|\W*[AB]\W?deild\W+Útgáfud.*|[\W_]*", re.S)       # heads and feet of the pages


def _paragraphs(page) -> tuple[list[str], bool]:
    """The paragraphs of a page of the gazette, and whether it is set in two columns."""
    out, right = [], 0
    for block in page.get_text("dict")["blocks"]:
        lines = [x for line in block.get("lines", []) if (x := _squash("".join(s["text"] for s in line["spans"])))]
        said = _squash(re.sub(r"(?<=[^\W\d])(?:\xad|-)\n(?=[a-zá-ö])", "", "\n".join(lines))).replace("\xad", "")
        if not _RUNNING.fullmatch(said):
            out.append(said)
            right += len(lines) > 1 and block["bbox"][0] > 285 and len(said) > 40
    return out, right > 1


def _annex(pdf: Path, body: str) -> tuple[str, bool]:
    """What the PDF has after the signatures and the website does not; and whether words are missing that cannot be read."""
    with fitz.open(pdf) as doc:
        pages = [_paragraphs(page) for page in doc]
    texts = [(p, columns) for ps, columns in pages for p in ps]
    signed = next((i for i, (p, _) in enumerate(texts) if re.match(r"\W*Gj[öo]r[tð]\b.{0,60}\d{4}", p)), len(texts))
    begin = next((i for i, (p, _) in enumerate(texts[signed + 1 : signed + 9], signed + 1) if _ANNEX.fullmatch(p)), len(texts))
    known, annex = _letters(body), texts[begin:]
    long = [x for p, _ in annex if len(x := _letters(p)) > 40]
    if long and sum(x[:40] in known for x in long) < len(long) / 2:
        columns = any(columns for _, columns in annex)          # their lines run together: the words, but not the sentences
        return "" if columns else "\n".join(p for p, _ in annex), columns
    return "", sum(len(_letters(p)) for p, _ in texts) > 1.3 * len(known) + 600


def read(advert: dict, pdf: Path | None = None) -> Reading | None:
    """The act, or None when the website has only its PDF. From the PDF, when at hand, come an annex the website lacks and
    the day in the heading, which settles it when the text and the website do not agree."""
    if not has_text(advert):
        return None
    title = title_of(advert["title"])
    rows = rows_of(advert["document"]["html"])
    while rows and not rows[0].mark and (_ON_TOP.fullmatch(rows[0].text) or (len(rows[0].text) > 8 and _letters(rows[0].text) in _letters(title))):
        rows.pop(0)                                 # the title again, or the website's own words
    blocks, preamble = blocks_of(_set_apart(rows))
    provisions, body = build(blocks)
    numbers = {p["num"] for p in provisions if p["num"]}
    lost = [n for n in range(1, max(numbers, default=0) + 1) if n not in numbers]
    problems = [f"{'grein' if len(lost) == 1 else 'greinar'} {_runs(lost)} {'fannst' if len(lost) == 1 else 'fundust'} ekki"] if lost else []
    when = _signed_on(advert)
    printed = next((d for line in body.split("\n") if _DATE_LINE.fullmatch(line) and (d := _date_in(line))), None)
    if printed and when and printed != when:
        headed = _in_heading(advert, pdf)
        near = printed.year == when.year and abs((printed - when).days) < 60       # else a misprint
        if headed or near:
            problems.append(f"dagsetning: {printed:%-d.%-m.%Y} í textanum, {when:%-d.%-m.%Y} á vefnum" + (f", {headed:%-d.%-m.%Y} í PDF-skjalinu" if headed else ""))
            when = headed or printed
    if pdf is not None and pdf.exists():
        annex, unread = _annex(pdf, f"{preamble or ''} {body}")
        if annex:
            body = f"{body}\n\n{annex}"
            problems.append("fylgiskjal er lesið úr PDF-skjalinu")
        elif unread:
            problems.append("hluti textans er aðeins í PDF-skjalinu")
    kind = kind_of(title)
    if kind == "Annað" and re.match(r"Úrskurður\b", title):
        kind = "Forsetaúrskurður"
    return Reading(title, kind, when or printed, provisions, body, preamble, [], problems)



# ── the PDF, when the website has nothing else ───────────────────────────────

_HIGHER = 75        # points: the text stands lower on these pages than on the scanned ones lay_out was made for
_GAP = 0.115        # of the size of the letters: within a word up to 0.10 ("LÖG", letter-spaced), between words 0.13 and more


def signs(word: str) -> str:
    """The PDFs have \\x01 for signs their fonts lacked: a fraction's stroke, degrees, a dash."""
    if "\x01" not in word:
        return word
    for lost, sign in ((r"(?<=\d)\x01(?=\d)", "/"), (r"(?<=\d)\x01(?=C?\W*$)", "°"), (r"(?<=\d\.)\x01(?=\d)", "–")):
        word = re.sub(lost, sign, word)
    return word.replace("\x01", "")


def _set_over(lines: list[dict]) -> list[dict]:
    """Lines of a second heading, in 30 and 12 points, that lies over the printed one (spring of 2003)."""
    def first(line: dict) -> dict:
        return line["spans"][0] if line["spans"] else {"size": 0, "font": ""}

    out: list[dict] = []
    for big in (line for line in lines if first(line)["size"] > 25):
        out += [line for line in lines if line is big or (first(line)["font"] == first(big)["font"] and 11.5 < first(line)["size"] < 12.5
                                                          and 0 < line["bbox"][1] - big["bbox"][1] < 100)]
    return out


def words_of(path: Path) -> list[list[tuple]]:
    """The words of each page. Some lines are set so tight that the PDF has no space between the words, only a gap."""
    pages = []
    with fitz.open(path) as doc:
        for page in doc:
            words: list[tuple] = []
            lines = [line for block in page.get_text("rawdict")["blocks"] for line in block.get("lines", [])]
            twice = _set_over(lines)
            for line in lines:
                if line in twice or "".join(c["c"] for s in line["spans"] for c in s["chars"]).strip() == "Gutenberg":     # the printer
                    continue
                word: list[tuple] = []
                for c, size in [(c, s["size"]) for s in line["spans"] for c in s["chars"]] + [(None, 1.0)]:
                    apart = c is None or c["c"].isspace() or (word and c["bbox"][0] - word[-1][1][2] > _GAP * size)
                    if apart and word:
                        words.append((word[0][1][0], min(b[1] for _, b in word) - _HIGHER, word[-1][1][2], max(b[3] for _, b in word) - _HIGHER,
                                      signs("".join(ch for ch, _ in word))))
                        word = []
                    if c is not None and not c["c"].isspace():
                        word.append((c["c"], c["bbox"]))
            pages.append(words)
    return pages


def read_pdf(advert: dict, path: Path) -> Reading | None:
    """The act out of its PDF, or None when the PDF is that of another act. Title and date are the website's."""
    number = advert["publicationNumber"]
    sheets = [st.lay_out(words) for words in words_of(path)]
    act = st.clip(sheets, st.Entry(number["number"], None, None, advert["title"], 1, len(sheets)))
    if not act.lines:
        return None
    reading = st.read_act(act, number["year"])
    title = title_of(advert["title"])
    return replace(reading, title=title, kind=kind_of(title), date=_signed_on(advert) or reading.date, page_offsets=[],
                   problems=[p for p in reading.problems if not p.startswith(("dagsetning", "fyrirsögnin"))])
