"""The web page's display helpers (app/static/index.html), run in node.

The helpers sit between two marker comments in the page's script so this test
runs the exact code the browser runs. Skipped only if node is not installed."""
import json
import re
import shutil
import subprocess

import pytest

from conftest import ROOT

PAGE = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
START, END = "// --- display helpers (tests/unit/test_page_format.py) ---", "// --- end display helpers ---"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_js(expr):
    assert START in PAGE and END in PAGE, "display helper markers missing from index.html"
    helpers = PAGE.split(START, 1)[1].split(END, 1)[0]
    out = subprocess.run(["node", "-e", helpers + "\nprocess.stdout.write(JSON.stringify(" + expr + "));"],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_num_uses_thousands_separators():
    assert run_js("[num(0), num(7), num(999), num(1000), num(13927), num(1234567)]") == \
        ["0", "7", "999", "1,000", "13,927", "1,234,567"]


def test_plural_with_separators():
    assert run_js('[plural(1, "list"), plural(0, "list"), plural(13927, "stuck candidate")]') == \
        ["1 list", "0 lists", "13,927 stuck candidates"]


def test_tab_labels():
    assert run_js('[tabLabel({name: "Dana Wu", stuck_count: 0, check_count: 2}),'
                  ' tabLabel({name: "Dana Wu", stuck_count: 12, check_count: 0}),'
                  ' tabLabel({name: "Mike Torres", stuck_count: 5557, check_count: 1})]') == \
        ["Dana Wu (0 stuck, 2 to check)", "Dana Wu (12 stuck)", "Mike Torres (5,557 stuck, 1 to check)"]


def test_check_line_agrees_with_the_count():
    one, two = run_js("[checkLine(1), checkLine(2)]")
    assert one.startswith("1 candidate under “Check these” needs a quick look")
    assert two.startswith("2 candidates under “Check these” need a quick look")


def test_render_uses_the_helpers():
    script = PAGE.split(END, 1)[1]
    assert "tabLabel(m)" in script and "checkLine(checkTotal)" in script
    assert '" + " + m.check_count' not in PAGE                 # old "(12 + 2 to check)" label
    assert re.search(r"el\(\"td\", num\(r\[1\]\)", script)    # counts table
    assert '"Row notes (" + num(dq.lines.length) + ")"' in script                       # data-quality headings
    assert '"Duplicates removed (" + num(dq.duplicates.length) + ")"' in script
