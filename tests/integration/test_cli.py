import subprocess
import sys

from conftest import ROOT

SAMPLE = ROOT / "data" / "sample.csv"


def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "stuck.py"), *map(str, args)],
                          capture_output=True, text=True, cwd=ROOT)


def test_cli_sample(tmp_path):
    out = tmp_path / "report"
    r = cli(SAMPLE, "--as-of", "2026-12-01", "--out", out)
    assert r.returncode == 0, r.stderr
    assert "All 47 rows are accounted for" in r.stdout
    assert "Dana Wu: 12 stuck, 2 to check" in r.stdout
    assert "Mike Torres: 4 stuck, 4 to check" in r.stdout
    assert "Unassigned: 5 stuck, 1 to check" in r.stdout
    assert sorted(p.name for p in out.iterdir()) == ["dana-wu.html", "index.html", "mike-torres.html", "unassigned.html"]


def test_cli_empty_file(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    r = cli(empty, "--out", tmp_path / "o")
    assert r.returncode == 0 and "File is empty: 0 rows read." in r.stdout


def test_cli_missing_column_exit_2(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("Name,Email\nAnn,a@x.com\n")
    r = cli(bad, "--out", tmp_path / "o")
    assert r.returncode == 2 and 'no "Status" column' in r.stderr
    assert not (tmp_path / "o").exists()


def test_cli_bad_date_exit_2(tmp_path):
    r = cli(SAMPLE, "--as-of", "01/12/2026", "--out", tmp_path / "o")
    assert r.returncode == 2 and "As-of date" in r.stderr


def test_cli_is_short():
    body = (ROOT / "stuck_tool" / "cli.py").read_text().split("def main(", 1)[1]
    assert len(body.splitlines()) <= 30
    assert len((ROOT / "stuck.py").read_text().splitlines()) == 3


def test_cli_has_no_share_unassigned_option(tmp_path):
    r = cli(SAMPLE, "--share-unassigned", "--out", tmp_path / "o")
    assert r.returncode == 2 and "unrecognized arguments: --share-unassigned" in r.stderr


DANA_ONLY = ("Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
             "Ann Lee,ann@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,\n")


def test_cli_removes_stale_manager_pages(tmp_path):
    out = tmp_path / "report"
    assert cli(SAMPLE, "--as-of", "2026-12-01", "--out", out).returncode == 0
    mine = out / "my-notes.html"
    mine.write_text("<html>my own notes</html>")
    small = tmp_path / "small.csv"
    small.write_text(DANA_ONLY)
    r = cli(small, "--as-of", "2026-12-01", "--out", out)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in out.iterdir()) == ["dana-wu.html", "index.html", "my-notes.html"]
    assert mine.read_text() == "<html>my own notes</html>"           # not ours: never touched
    assert "Removed 2 old page(s)" in r.stdout


def test_cli_rejected_file_leaves_previous_pages_alone(tmp_path):
    out = tmp_path / "report"
    cli(SAMPLE, "--as-of", "2026-12-01", "--out", out)
    bad = tmp_path / "bad.csv"
    bad.write_text("Name,Email\nAnn,a@x.com\n")
    assert cli(bad, "--out", out).returncode == 2
    assert len(list(out.iterdir())) == 4
