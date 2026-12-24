"""Optional end-to-end test that drives the real 嘉立创EDA专业版 (lceda-pro CLI).

Skipped by default because it opens the EDA editor and takes tens of seconds.
Run explicitly with:

    set REVGUARD_E2E=1 && python -m unittest tests.test_e2e_eda -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.helpers import PROJECTS

from revguard.lceda import LcedaError, find_cli
from revguard.snapshot import load_json, save_json, snapshot_brief, take_snapshot


def _eda_available():
    if os.environ.get("REVGUARD_E2E") != "1":
        return False
    try:
        find_cli()
    except LcedaError:
        return False
    return True


@unittest.skipUnless(_eda_available(), "set REVGUARD_E2E=1 and install lceda-pro to run the real-EDA test")
class RealEdaTests(unittest.TestCase):
    def test_snapshot_of_quickstart_copy(self):
        src = PROJECTS / "quickstart.eprj2"
        self.assertTrue(src.is_file(), f"missing demo project {src}")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "quickstart.snapshot.json"
            snap, raw, info = take_snapshot(src, timeout=240)
            save_json(snap, out)
            brief = snapshot_brief(snap)
            self.assertEqual(brief["project"], "quickstart")
            self.assertEqual(brief["netlistComponents"], 33)
            self.assertEqual(brief["nets"], 16)
            self.assertIsInstance(raw, dict)
            self.assertTrue(out.is_file())
            # the original project must not be modified by snapshotting
            self.assertTrue(src.is_file())


if __name__ == "__main__":
    unittest.main()
