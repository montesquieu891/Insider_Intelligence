"""SHA-256 guard of the frozen baseline (insider_intel.frozen_guard) and the CI workflow running it.

Fully offline (socket guard on every test); tampering is simulated on temporary copies, the
repository's frozen files are only read.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from insider_intel import frozen_guard
from insider_intel.lakehouse.offline import no_network_guard

ROOT = frozen_guard.PROJECT_ROOT
WORKFLOWS = ROOT / ".github" / "workflows"
FROZEN = {
    "src/insider_intel/parsers/footnote_flags.py",
    "src/insider_intel/parsers/form4.py",
    "src/insider_intel/lakehouse/audit_pilot.py",
    "docs/03_preregistered_protocol.md",
    "data/golden/golden_manifest.json",
    "docs/03d_amendment_insample_2016_2022.md",
}


@pytest.fixture(autouse=True)
def _offline() -> Iterator[None]:
    with no_network_guard() as guard:
        yield
    assert guard["attempts"] == 0


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _fake_repo(tmp_path: Path, files: dict[str, bytes], listed: dict[str, list[str]]) -> Path:
    for rel, data in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    lines = ["# frozen", ""] + [f"  * `{p}` (v{i}) — `{h}`"
                                for p, hs in listed.items() for i, h in enumerate(hs)]
    (tmp_path / "CLAUDE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


def test_claude_md_lists_the_frozen_baseline() -> None:
    listed = frozen_guard.listed_hashes()
    assert set(listed) == FROZEN
    # the protocol carries its amendment chain: original, +03a, +03a+03b, +03a+03b+03c (current)
    assert listed["docs/03_preregistered_protocol.md"][0].startswith("826ece4e")
    assert listed["docs/03_preregistered_protocol.md"][-1].startswith("0532b6cb")
    assert len(listed["docs/03_preregistered_protocol.md"]) == 4


def test_repository_frozen_files_are_intact() -> None:
    checks = frozen_guard.verify()
    assert {c.path for c in checks} == FROZEN
    assert all(c.ok for c in checks), [(c.path, c.actual) for c in checks if not c.ok]
    assert frozen_guard.main([]) == 0


def test_line_endings_only_still_match(tmp_path: Path) -> None:
    """A hash taken on a CRLF (Windows) checkout matches the LF bytes git stores, and back."""
    crlf, lf = b'{\r\n  "a": 1\r\n}\r\n', b'{\n  "a": 1\n}\n'
    root = _fake_repo(tmp_path, {"m.json": lf, "n.txt": crlf},
                      {"m.json": [_sha(crlf)], "n.txt": [_sha(lf)]})
    by_path = {c.path: c for c in frozen_guard.verify(root)}
    assert by_path["m.json"].ok and by_path["m.json"].rendering == "lf->crlf"
    assert by_path["n.txt"].ok and by_path["n.txt"].rendering == "crlf->lf"


def test_content_change_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    original = b"RULES = ('v3',)\n"
    root = _fake_repo(tmp_path, {"src/frozen.py": original.replace(b"v3", b"v4")},
                      {"src/frozen.py": [_sha(original)]})
    [check] = frozen_guard.verify(root)
    assert not check.ok and check.actual is not None
    assert frozen_guard.main(["--root", str(root)]) == 1
    assert "::error file=src/frozen.py" in capsys.readouterr().err


def test_last_listed_hash_is_current(tmp_path: Path) -> None:
    old, new = b"protocol\n", b"protocol\n\n## Amendment\n"
    root = _fake_repo(tmp_path, {"docs/p.md": old}, {"docs/p.md": [_sha(old), _sha(new)]})
    [check] = frozen_guard.verify(root)
    assert check.history == (_sha(old),) and check.expected == _sha(new)
    assert not check.ok  # reverting to a superseded version is a mismatch too


def test_missing_file_fails(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path, {}, {"data/golden/golden_manifest.json": ["0" * 64]})
    [check] = frozen_guard.verify(root)
    assert check.actual is None and not check.ok
    assert frozen_guard.main(["--root", str(root)]) == 1


def test_ci_workflow_runs_lint_tests_and_guard() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"push:\s*\n\s*branches:\s*\[\s*main\s*\]", ci)
    assert re.search(r"pull_request:\s*\n\s*branches:\s*\[\s*main\s*\]", ci)
    for step in ("ruff check .", "python -m pytest", "python -m insider_intel.frozen_guard"):
        assert step in ci, step
    assert "secrets." not in ci  # the offline suite needs no credential


@pytest.mark.parametrize("name", ["ci.yml", "live_sync_deploy.yml"])
def test_workflows_use_node24_action_majors(name: str) -> None:
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(actions/[\w/-]+)@(v\d+)", text)
    assert uses
    floor = {"actions/checkout": 7, "actions/setup-python": 7, "actions/cache": 6,
             "actions/cache/restore": 6, "actions/cache/save": 6, "actions/upload-artifact": 7}
    for action, tag in uses:
        assert int(tag[1:]) >= floor[action], (action, tag)
