#!/usr/bin/env python3
"""docpdf's benchmark: 500 real Word documents, converted and compared with the PDFs Microsoft Word made of them.

    bench_corpus.py fetch DIR [--base URL]                 download the documents, each checked against its SHA-256
    bench_corpus.py run DIR --out FILE [--command CMD] [--jobs N] [--limit N] [--gate S] [--series CSV]
                    [--sensors CMD --sensors-label TEXT]   convert them all and write the run file
    bench_corpus.py again DIR FILE [--command CMD]         give the failed documents of an untimed run a second try
    bench_corpus.py show FILE                              print a run file's figures
    bench_corpus.py publish FILE [--root REPO]             put a run into docs/benchmarks and redraw the pages
    bench_corpus.py conditions --check [--root REPO]       exit 1 when the page's Test conditions are out of date

The documents are listed in documents.csv beside this file, with their SHA-256 and the number of pages in Word's own
PDF. They come from the Office Render Corpus on Hugging Face, pinned to one revision, and aren't part of this repo:
keep them in a folder of their own. A run file holds file names, counts and seconds, and no words from a document.

CMD is the docpdf to measure ("docpdf" by default), so an older version can be measured on the same documents. One
document is converted at a time, in a process of its own, and timed from start to exit; one conversion before the clock
starts keeps LibreOffice's first start out of it. --jobs converts several at once, and then nothing is timed. A
document that fails or takes over five minutes counts as a failure and is never dropped; what docpdf said about it is
printed and not kept. On a busy computer a failure can be the computer's: again converts the failed documents of an
untimed run once more, one at a time, and marks them in the run file. A timed run gets no second try. A run stops when
a document isn't the listed one, and is void when docpdf or LibreOffice changed under it. Only a run over the whole
list can be published.

Needs Python 3.10 and, for the Test conditions, macOS on Apple silicon. Temperatures and power need a sensor reader:
--sensors, see scripts/bench_conditions.py. The label is what the published run calls it, instead of the command.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime
import hashlib
import http.client
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import bench_conditions  # noqa: E402
import bench_history  # noqa: E402

DATASET = "happendev/office-render-corpus"
REVISION = "39314a8516bc5f49cafd6972ad603d21ccbf6b17"
BASE = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/"
LISTING = HERE / "documents.csv"
TIMEOUT = 300  # what docpdf gets per document
GRACE = 60  # and how much longer docpdf itself may take, since it stops a LibreOffice that hangs
START, END = "<!-- bench-conditions:start -->", "<!-- bench-conditions:end -->"

METRICS = {
    "same_pages": ("Same number of pages as Word's PDF", "%", "higher"),
    "caught": ("Different page counts docpdf warns about", "%", "higher"),
    "no_warning": ("Documents without a warning", "%", "higher"),
    "other_fonts": ("Fonts per document that it doesn't ask for", "", "lower"),
    "seconds": ("Seconds per document", "s", "lower"),
}


def documents(listing: Path) -> list:
    with open(listing, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        row["name"] = row["document"].rsplit("/", 1)[-1]
        row["word_pages"] = int(row["word_pages"]) if row["word_pages"] else None
    if len({row["name"].casefold() for row in rows}) != len(rows):
        sys.exit(f"{listing}: two documents have the same file name")
    return rows


# --- fetch


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_one(base: str, row: dict, folder: Path) -> str:
    target = folder / row["name"]
    if target.exists() and sha256(target) == row["sha256"]:
        return "already there"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(base + urllib.parse.quote(row["document"]), timeout=60) as answer:
                data = answer.read()
            break
        except (OSError, http.client.HTTPException) as exc:
            problem = f"failed: {exc}"
            time.sleep(attempt * 5)
    else:
        return problem
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        return "failed: another SHA-256 than listed, not kept"
    part = target.with_name(target.name + ".part")
    part.write_bytes(data)
    os.replace(part, target)
    return "fetched"


def fetch(folder: Path, base: str, rows: list) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        said = list(pool.map(lambda row: fetch_one(base, row, folder), rows))
    for outcome in sorted(set(said)):
        print(f"{said.count(outcome):5}  {outcome}")
    return 1 if any(s.startswith("failed") for s in said) else 0


# --- run


# LibreOffice alone, so the figures stay comparable from release to release, whatever else is installed.
ENGINE = ("--engine", "libreoffice")


def convert(command: list, source: Path, out: Path) -> dict:
    """docpdf's JSON result for one document, with the seconds from its start to its exit."""
    began = time.monotonic()
    try:
        done = subprocess.run(
            [*command, "--json", "--overwrite", *ENGINE, "--timeout", str(TIMEOUT), "-o", str(out), str(source)],
            capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT + GRACE, stdin=subprocess.DEVNULL,
        )
        result = json.loads(done.stdout)["results"][0]
        said = result.get("error")
    except subprocess.TimeoutExpired:
        result, said = {"ok": False, "failed": "docpdf hung"}, None
    except (ValueError, KeyError, IndexError):
        result, said = {"ok": False, "failed": "no result"}, done.stderr.strip()[-500:]
    result["seconds"] = time.monotonic() - began
    if not result.get("ok"):
        why = ": ".join(filter(None, (result.get("failed"), said))) or "docpdf didn't say why"
        print(f"{source.name} failed after {result['seconds']:.0f} s: {why}", file=sys.stderr, flush=True)
    return result


def record(row: dict, result: dict, timed: bool) -> dict:
    """What the run file keeps of a result: counts and docpdf's own names for problems, never a warning's words."""
    kept = {"document": row["name"], "word_pages": row["word_pages"]}
    if not result.get("ok"):
        kept["failed"] = result.get("failed", "docpdf reported an error")
    else:
        try:
            kept.update(
                pages=result["pages"],
                warnings=len(result["warnings"]),
                page_warning=result.get("expected_pages") not in (None, result["pages"]),
                # Until 0.1.10 a font that drew only symbols was among the swapped ones. The benchmark counts both.
                other_fonts=len(result["unexpected_fonts"]) + len(result.get("symbol_fonts", [])),
            )
        except (KeyError, TypeError):
            kept["failed"] = "a result without the usual fields"
        if "problems" in result:
            kept["problems"] = result["problems"]
    if timed:
        kept["seconds"] = round(result["seconds"], 2)
    return kept


def share(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def figures(records: list) -> dict:
    """The run's metrics. A failed document has no matching page count, no warning-free PDF and no caught difference."""
    made = [r for r in records if "failed" not in r]
    in_word = [r for r in records if r["word_pages"]]
    same = [r for r in in_word if r.get("pages") == r["word_pages"]]
    other = [r for r in in_word if r.get("pages") != r["word_pages"]]
    timed = [r["seconds"] for r in records if "seconds" in r]
    return {
        "documents": len(records),
        "failed": len(records) - len(made),
        "with_a_word_pdf": len(in_word),
        "false_page_warnings": sum(r["page_warning"] for r in same),
        "same_pages": share(len(same), len(in_word)),
        "caught": share(sum(bool(r.get("page_warning")) for r in other), len(other)),
        "no_warning": share(sum(not r["warnings"] for r in made), len(records)),
        "other_fonts": round(sum(r["other_fonts"] for r in made) / len(made), 3) if made else None,
        "seconds": round(sum(timed) / len(timed), 2) if timed and len(timed) == len(records) else None,
    }


def tool(command: list) -> dict:
    """The versions of docpdf and of the LibreOffice it uses."""
    version = subprocess.run([*command, "--version"], capture_output=True, text=True, check=True).stdout.split()[-1]
    said = subprocess.run([*command, "--engines", "--json"], capture_output=True, text=True, check=True).stdout
    office = next(e for e in json.loads(said)["engines"] if e["name"] == "libreoffice")
    return {"docpdf": version, "libreoffice": office["version"]}


def not_as_listed(folder: Path, rows: list) -> int:
    """How many documents are missing or aren't the listed ones."""
    wrong = [r["name"] for r in rows if not (folder / r["name"]).is_file() or sha256(folder / r["name"]) != r["sha256"]]
    if wrong:
        print(f"{len(wrong)} of {len(rows)} documents aren't in {folder} as listed: run fetch first", file=sys.stderr)
    return len(wrong)


def one(command: list, folder: Path, row: dict, pdfs: Path, timed: bool) -> dict:
    result = convert(command, folder / row["name"], pdfs)
    for made in pdfs.glob(Path(row["name"]).stem + ".pdf"):
        made.unlink()
    return record(row, result, timed)


def write(kept: dict, records: list, out: Path) -> int:
    kept["figures"] = figures(records)
    kept["documents"] = records
    out.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return show(out)


def run(folder: Path, out: Path, command: list, listing: Path, limit: int | None = None, jobs: int = 1,
        gate: float | None = None, series: Path | None = None, sensors: str | None = None,
        sensors_label: str | None = None) -> int:
    sensors = sensors or os.environ.get("BENCH_CONDITIONS_SENSORS")
    if sensors and not sensors_label:
        print("the sensor reader needs a --sensors-label: without one the run file names the command, with its folder",
              file=sys.stderr)
        return 2
    rows = documents(listing)[:limit]
    if not_as_listed(folder, rows):
        return 2
    timed = jobs == 1
    machine = bench_conditions.machine()
    kept = {"schema": 1, "dataset": {"id": DATASET, "revision": REVISION}, "list_sha256": sha256(listing),
            "date": str(datetime.date.today()), "tool": tool(command),
            "machine": {k: machine.get(k) for k in ("name", "chip", "memory_gb")}}
    with tempfile.TemporaryDirectory(prefix="docpdf-bench-") as pdfs:
        if timed:
            convert(command, folder / rows[0]["name"], Path(pdfs))
            recorder = bench_conditions.Recorder(series=str(series) if series else None, sensors=sensors,
                                                 sensors_label=sensors_label)
            if gate:
                recorder.wait_until_cool(max_wait=gate)
            else:
                recorder.baseline(30)
            with recorder:
                records = [one(command, folder, row, Path(pdfs), timed) for row in rows]
            kept["conditions"] = recorder.result(work={"documents": len(rows)})
        else:
            with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
                records = list(pool.map(lambda row: one(command, folder, row, Path(pdfs), timed), rows))
    if tool(command) != kept["tool"]:
        print(f"docpdf or LibreOffice changed during the run: {kept['tool']} became {tool(command)}. Nothing kept.",
              file=sys.stderr)
        return 1
    return write(kept, records, out)


def again(folder: Path, path: Path, command: list, listing: Path) -> int:
    """One more try for each failed document of an untimed run. A document gets a second try and never a third."""
    kept = json.loads(path.read_text(encoding="utf-8"))
    if "conditions" in kept:
        print(f"{path} is a timed run: its failures stay", file=sys.stderr)
        return 2
    if kept["list_sha256"] != sha256(listing) or kept["tool"] != tool(command):
        print(f"{path} was made with another list, docpdf or LibreOffice: its failures stay", file=sys.stderr)
        return 2
    records = kept["documents"]
    failed = {r["document"] for r in records if "failed" in r and "tries" not in r}
    rows = {r["name"]: r for r in documents(listing) if r["name"] in failed}
    if not_as_listed(folder, list(rows.values())):
        return 2
    with tempfile.TemporaryDirectory(prefix="docpdf-bench-") as pdfs:
        records = [dict(one(command, folder, rows[r["document"]], Path(pdfs), False), tries=2)
                   if r["document"] in rows else r for r in records]
    return write(kept, records, path)


def show(path: Path) -> int:
    kept = json.loads(path.read_text(encoding="utf-8"))
    print(f"docpdf {kept['tool']['docpdf']}, LibreOffice {kept['tool']['libreoffice']}, {kept['date']}")
    for name, value in kept["figures"].items():
        print(f"{value!s:>8}  {METRICS[name][0] if name in METRICS else name.replace('_', ' ')}")
    second = sum("tries" in r for r in kept["documents"])
    if second:
        print(f"{second:>8}  documents had a second try")
    for reason in kept.get("conditions", {}).get("not_clean") or []:
        print(f"not clean: {reason}")
    return 0


# --- publish


def entry(kept: dict) -> dict:
    """The run as history.json lists it. Seconds are published from a clean run only.

    The run file is named for what makes the entry a different one: the version, the Mac, LibreOffice and the dataset.
    """
    clean = kept.get("conditions", {}).get("clean")
    machine = kept["machine"]
    values = {k: kept["figures"][k] for k in METRICS if k != "seconds" or clean}
    mac = f"{machine['name']} {machine['chip'].removeprefix('Apple ')}".lower().replace(" ", "-")
    variant = f"libreoffice-{kept['tool']['libreoffice']}"  # another LibreOffice starts a new line in the chart
    return {
        "version": kept["tool"]["docpdf"],
        "date": kept["date"],
        "mac": {"id": mac,
                "description": f"{machine['name']}, {machine['chip']}, {machine['memory_gb']} GB"},
        "dataset": kept["dataset"],
        "variant": variant,
        "run": f"docs/benchmarks/run-{kept['tool']['docpdf']}-{mac}-{variant}-{kept['dataset']['revision'][:7]}.json",
        "metrics": {k: dict(zip(("label", "unit", "better"), METRICS[k]), value=v) for k, v in values.items()
                    if v is not None},
    }


def publish(path: Path, root: Path) -> int:
    kept = json.loads(path.read_text(encoding="utf-8"))
    if kept["list_sha256"] != sha256(LISTING) or len(kept["documents"]) != len(documents(LISTING)):
        print(f"{path} isn't a run over all of {LISTING.name}: not published", file=sys.stderr)
        return 2
    if "conditions" in kept:
        kept["conditions"] = bench_conditions.public(kept["conditions"])
    # A LibreOffice release has three numbers. The fourth counts the builds on the way to it.
    kept["tool"]["libreoffice"] = ".".join(kept["tool"]["libreoffice"].split(".")[:3])
    folder = root / "docs/benchmarks"
    folder.mkdir(parents=True, exist_ok=True)
    new = entry(kept)
    (root / new["run"]).write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    history = folder / "history.json"
    known = json.loads(history.read_text(encoding="utf-8")) if history.exists() else {
        "schema": 1, "tool": "docpdf", "entries": []}
    key = ("version", "mac", "dataset", "variant")
    known["entries"] = [e for e in known["entries"] if "no_run" in e or any(e[k] != new[k] for k in key)] + [new]
    known["entries"].sort(key=lambda e: [int(n) for n in e["version"].split(".")])
    history.write_text(json.dumps(known, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return conditions(root, check=False) or bench_history.main(["render", "--root", str(root)])


def conditions_section(root: Path) -> str:
    """The Test conditions of the newest release that has a timed run."""
    history = json.loads((root / "docs/benchmarks/history.json").read_text(encoding="utf-8"))
    for listed in reversed(history["entries"]):
        kept = json.loads((root / listed["run"]).read_text(encoding="utf-8")) if "run" in listed else {}
        if "conditions" in kept:
            link = listed["run"].removeprefix("docs/")
            return (
                "## Test conditions\n\nWhat the newest timed run ran under, recorded by `scripts/bench_conditions.py`. "
                "A run that isn't clean has no seconds per document in the table above.\n\n"
                f"**docpdf {listed['version']} with LibreOffice {kept['tool']['libreoffice']}**, {listed['date']}, "
                f"{listed['mac']['description']} ([`{Path(link).name}`]({link})):\n\n"
                + bench_conditions.table(kept["conditions"], "docpdf", ("documents", 100, "100 documents")).strip()
            )
    return "No timed run yet."


def conditions(root: Path, check: bool) -> int:
    page = root / "docs/benchmarks.md"
    text = page.read_text(encoding="utf-8")
    if text.count(START) != 1 or text.count(END) != 1:
        print(f"{page}: needs {START} and {END} once each", file=sys.stderr)
        return 2
    before, rest = text.split(START)
    new = f"{before}{START}\n{conditions_section(root)}\n{END}{rest.split(END)[1]}"
    if check:
        if new != text:
            print(f"{page}: the Test conditions are out of date", file=sys.stderr)
        return int(new != text)
    page.write_text(new, encoding="utf-8")
    return 0


def words(command, windows=os.name == "nt"):
    """A command line as a list. On Windows a backslash is part of a path."""
    return shlex.split(command.replace("\\", "\\\\") if windows else command)


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", type=Path, default=LISTING, help="another list of documents, for a trial")
    verbs = parser.add_subparsers(dest="verb", required=True)
    p = verbs.add_parser("fetch")
    p.add_argument("folder", type=Path)
    p.add_argument("--base", default=BASE)
    p = verbs.add_parser("run")
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--command", default="docpdf")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--limit", type=int)
    p.add_argument("--gate", type=float, help="wait up to this many seconds for a cool, idle Mac")
    p.add_argument("--series", type=Path)
    p.add_argument("--sensors", metavar="CMD", help="reads temperatures and power")
    p.add_argument("--sensors-label", metavar="TEXT", help="what the run file calls the reader")
    p = verbs.add_parser("again")
    p.add_argument("folder", type=Path)
    p.add_argument("file", type=Path)
    p.add_argument("--command", default="docpdf")
    verbs.add_parser("show").add_argument("file", type=Path)
    p = verbs.add_parser("publish")
    p.add_argument("file", type=Path)
    p.add_argument("--root", type=Path, default=HERE.parent)
    p = verbs.add_parser("conditions")
    p.add_argument("--check", action="store_true")
    p.add_argument("--root", type=Path, default=HERE.parent)
    args = parser.parse_args(argv)
    if args.verb == "fetch":
        return fetch(args.folder, args.base, documents(args.list))
    if args.verb == "run":
        return run(args.folder, args.out, words(args.command), args.list, args.limit, args.jobs, args.gate,
                   args.series, args.sensors, args.sensors_label)
    if args.verb == "again":
        return again(args.folder, args.file, words(args.command), args.list)
    if args.verb == "show":
        return show(args.file)
    if args.verb == "publish":
        return publish(args.file, args.root)
    return conditions(args.root, args.check)


if __name__ == "__main__":
    sys.exit(main())
