"""Build the release wheel from a commit, and print its SHA-256 and file name.

docpdf is installed from the wheel attached to its GitHub release, and the release page lists that wheel's SHA-256.
With the build backend pinned exactly (pyproject.toml), one commit builds the same wheel byte for byte on macOS, so
anyone with a Mac can rebuild a released wheel from its tag. This builds it with ``uv build --wheel`` from a clean
export of the commit (``git archive``, so an uncommitted edit never reaches it). A wheel is compressed by the zlib of
the Python that builds it, and the release wheel is built on macOS: with another zlib the same files can come out as
other bytes.

    python3 tools/build_wheel.py               # build HEAD, print "<sha256>  <file name>"
    python3 tools/build_wheel.py --out DIR     # and keep the built wheel in DIR
    python3 tools/build_wheel.py --commit SHA  # build that commit instead (scripts/release.sh)

Needs git and uv (UV names another uv); standard library otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r'^__version__ = "(\d+\.\d+\.\d+)"', re.M)


def wheel_name(version: str) -> str:
    return f"docpdf-{version}-py3-none-any.whl"


def _run(cmd: list[str], **kw) -> None:
    try:
        subprocess.run(cmd, check=True, **kw)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"build_wheel: {cmd[0]} failed: {exc}") from None


def build(root: Path = ROOT, out: Path | None = None, commit: str = "HEAD") -> tuple[str, str]:
    """Build the commit's wheel and return (sha256, file name). ``out``: a folder to keep a copy of the wheel in."""
    uv = os.environ.get("UV") or "uv"
    if not shutil.which(uv):
        raise SystemExit(f"build_wheel: needs uv (https://docs.astral.sh/uv/), and {uv} isn't found")
    # hatchling stamps every file with its own fixed date only while SOURCE_DATE_EPOCH is unset.
    env = {k: v for k, v in os.environ.items() if k != "SOURCE_DATE_EPOCH"}
    with tempfile.TemporaryDirectory(prefix="docpdf-wheel-") as tmp:
        src, dist, tar = Path(tmp) / "src", Path(tmp) / "dist", Path(tmp) / "head.tar"
        src.mkdir()
        _run(["git", "-C", str(root), "archive", "--format=tar", "-o", str(tar), commit])
        _run(["tar", "-x", "-f", str(tar), "-C", str(src)])
        m = VERSION.search((src / "src" / "docpdf" / "__init__.py").read_text(encoding="utf-8"))
        if not m:
            raise SystemExit(f"build_wheel: src/docpdf/__init__.py at {commit} has no __version__ line")
        name = wheel_name(m.group(1))
        _run([uv, "build", "--wheel", "--out-dir", str(dist), str(src)], env=env, stdout=sys.stderr)
        built = sorted(p.name for p in dist.glob("*.whl"))      # uv also leaves a .gitignore there
        if built != [name]:
            raise SystemExit(f"build_wheel: expected uv to build {name}, it built {built}")
        sha = hashlib.sha256((dist / name).read_bytes()).hexdigest()
        if out is not None:
            out.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist / name, out / name)
    return sha, name


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="build_wheel.py", description="Build the release wheel from a commit and print "
                                 "its SHA-256 and file name.")
    ap.add_argument("--out", type=Path, metavar="DIR", help="keep a copy of the built wheel in DIR")
    ap.add_argument("--commit", default="HEAD", metavar="COMMIT", help="build this commit (default: HEAD)")
    args = ap.parse_args(argv)
    sha, name = build(ROOT, args.out, args.commit)
    print(f"{sha}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
