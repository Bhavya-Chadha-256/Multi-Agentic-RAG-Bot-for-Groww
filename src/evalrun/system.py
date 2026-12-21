"""E25 (edits, approvals and rejections touch only their target): the state-diff suite's results.

Each system row names its test, "(test 2.2)", in its expected behaviour; the row passes when that test does.
A row about running a still-pending action maps to test 2.9, which the suite adds to the eight.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from evalrun.golden import REPO, Row

SUITE = "tests/test_state_diff.py"
TEST_NUMBER = re.compile(r"\(test (2\.\d)")


def run_state_diff_suite() -> dict[str, bool]:
    """'2.1' -> passed, for each of the eight tests."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.xml"
        subprocess.run([sys.executable, "-m", "pytest", "-q", SUITE, f"--junitxml={report}"], cwd=REPO,
                       capture_output=True, check=False)  # fmt: skip
        cases = ElementTree.parse(report).getroot().iter("testcase")
        results = {}
        for case in cases:
            found = re.match(r"test_(2)_(\d)_", case.get("name", ""))
            if found:
                results[f"{found.group(1)}.{found.group(2)}"] = not list(case)  # no failure or error child
        return results


def system_outputs(rows: list[Row], results: dict[str, bool]) -> dict[str, dict]:
    outputs = {}
    for row in rows:
        found = TEST_NUMBER.search(row.expected_behavior)
        number = found.group(1) if found else ("2.9" if "still pending" in row.user_input else None)
        if number in results:
            outputs[row.test_id] = {"status": "tested", "test": number, "passed": results[number]}
    return outputs
