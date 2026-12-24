"""Regenerate the offline demonstration results under examples/demo/.

Usage (from the revguard repo root):

    python scripts/build_demo.py

The demo uses pre-captured snapshots, so it does NOT need JLCEDA Pro and is
reproducible on any OS with Python 3.10+. Every case writes:
    examples/demo/<case>.check.json   (machine-readable gate result)
    examples/demo/<case>.report.md    (human-readable review report)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from revguard.contract import load_contract  # noqa: E402
from revguard.gate import evaluate  # noqa: E402
from revguard.report import render_report  # noqa: E402
from revguard.snapshot import load_json, save_json  # noqa: E402

DEMO = ROOT / "examples" / "demo"

# (case name, baseline snapshot, candidate snapshot, contract)
CASES = [
    ("quick-baseline-selfcheck", "quick-baseline.json", "quick-baseline.json", "quickstart-minimal.json"),
    ("quick-bad-supplier", "quick-baseline.json", "quick-bad-supplier.snapshot.json", "quickstart-minimal.json"),
    ("quick-bad-rename", "quick-baseline.json", "quick-bad-rename.snapshot.json", "quickstart-minimal.json"),
    ("quick-fixed-minimal", "quick-baseline.json", "quick-fixed.snapshot.json", "quickstart-minimal.json"),
    ("quick-fixed-strict", "quick-baseline.json", "quick-fixed.snapshot.json", "quickstart-import-strict.json"),
    ("quick-fixed-accepted", "quick-baseline.json", "quick-fixed.snapshot.json", "quickstart-import-accepted.json"),
]


def main() -> int:
    for name, base_name, cand_name, contract_name in CASES:
        baseline = load_json(DEMO / base_name)
        candidate = load_json(DEMO / cand_name)
        contract = load_contract(DEMO / contract_name)
        result = evaluate(contract, baseline, candidate)
        save_json(result, DEMO / f"{name}.check.json")
        (DEMO / f"{name}.report.md").write_text(render_report(result, contract), encoding="utf-8")
        print(
            f"{name:26s} {result['verdict']:4s}  "
            f"{result['summary']['passed']}/{result['summary']['total']}  "
            f"contract={contract.get('id')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
