"""SHA-256 guard of the frozen research baseline listed in CLAUDE.md (§ "Línea base CONGELADA").

CLAUDE.md lists every frozen file as a bullet ``* `path` (note) — `sha256` ``. A path may be
listed more than once (the pre-registered protocol gains one hash per versioned amendment): the
last listed hash is the current one, earlier ones are history. The guard recomputes each file's
SHA-256 and fails on any mismatch or missing file::

    python -m insider_intel.frozen_guard            # exit 0 = intact, 1 = mismatch

Line endings: ``.gitattributes`` stores every text file with LF, but some hashes were taken on a
Windows checkout with CRLF (``data/golden/golden_manifest.json``). A file therefore matches when
its bytes, or the same bytes with only the line endings converted (LF <-> CRLF), hash to the
listed value. Any change to the content itself still changes both renderings. Read-only: this
module never writes a file and never opens a socket.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLAUDE_MD = PROJECT_ROOT / "CLAUDE.md"

# "  * `src/insider_intel/parsers/form4.py` — `576571e3...`" (optional note between path and dash)
HASH_LINE = re.compile(r"^\s*[*-]\s+`(?P<path>[^`]+)`.*?[—-]\s*`(?P<sha>[0-9a-f]{64})`\s*$")


@dataclass(frozen=True)
class Check:
    path: str
    expected: str
    history: tuple[str, ...]
    actual: str | None  # None = missing file
    rendering: str | None  # "as-is", "crlf->lf", "lf->crlf" or None

    @property
    def ok(self) -> bool:
        return self.rendering is not None


def listed_hashes(claude_md: Path = CLAUDE_MD) -> dict[str, list[str]]:
    """path -> every hash CLAUDE.md lists for it, in document order (last = current)."""
    out: dict[str, list[str]] = {}
    for line in claude_md.read_text(encoding="utf-8").splitlines():
        m = HASH_LINE.match(line)
        if m:
            out.setdefault(m["path"], []).append(m["sha"])
    return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _renderings(data: bytes) -> list[tuple[str, bytes]]:
    lf = data.replace(b"\r\n", b"\n")
    out = [("as-is", data)]
    if lf != data:
        out.append(("crlf->lf", lf))
    if b"\r" not in data and b"\n" in data:
        out.append(("lf->crlf", data.replace(b"\n", b"\r\n")))
    return out


def check_file(root: Path, path: str, hashes: list[str]) -> Check:
    expected, history = hashes[-1], tuple(hashes[:-1])
    f = root / path
    if not f.is_file():
        return Check(path, expected, history, None, None)
    data = f.read_bytes()
    rendering = next((name for name, b in _renderings(data) if _sha(b) == expected), None)
    return Check(path, expected, history, _sha(data), rendering)


def verify(root: Path = PROJECT_ROOT, claude_md: Path | None = None) -> list[Check]:
    listed = listed_hashes(claude_md or root / "CLAUDE.md")
    if not listed:
        raise ValueError("CLAUDE.md lists no frozen file hashes")
    return [check_file(root, path, hashes) for path, hashes in listed.items()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT)
    args = ap.parse_args(argv)
    checks = verify(args.root)
    for c in checks:
        status = "OK  " if c.ok else ("MISS" if c.actual is None else "FAIL")
        detail = (f"({c.rendering})" if c.ok else
                  "missing file" if c.actual is None else f"got {c.actual}")
        print(f"{status} {c.path}  {c.expected[:16]}...  {detail}")
    bad = [c for c in checks if not c.ok]
    print(f"{len(checks) - len(bad)}/{len(checks)} frozen files intact")
    if bad:
        for c in bad:
            print(f"::error file={c.path},title=Frozen file changed::SHA-256 does not match "
                  f"CLAUDE.md ({c.expected})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
