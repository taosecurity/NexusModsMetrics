"""Tests for the kit build and record.py, run in a temporary copy of the repo with the vendored kit (the GitHub
Actions path: no tools folder beside the repo, so build.py uses vendor\\sitekit and needs --no-deny). No network.

Run from the repo folder:  python -m unittest discover -s tests
"""
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SKIP = {".git", "docs", "site", "__pycache__", ".pytest_cache", "tests"}


def tree_hashes(folder):
    out = {}
    for dp, _, files in os.walk(folder):
        for f in files:
            full = os.path.join(dp, f)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, folder)] = hashlib.sha256(fh.read()).hexdigest()
    return out


class KitBuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="nmm-test-")
        cls.repo = os.path.join(cls.tmp, "NexusModsMetrics")
        shutil.copytree(REPO, cls.repo, ignore=lambda d, names: [n for n in names if n in SKIP and d == REPO])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_py(self, *args):
        return subprocess.run([sys.executable, "-I", *args], capture_output=True, text=True, cwd=self.repo)

    def test_build_reads_data_only(self):
        data = os.path.join(self.repo, "data")
        before = tree_hashes(data)
        r = self.run_py(os.path.join(self.repo, "build.py"), "--no-deny")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RESULT: built 1 page(s)", r.stdout)
        self.assertEqual(tree_hashes(data), before, "the page build changed data/")
        with open(os.path.join(self.repo, "docs", "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn('<script type="application/json" id="data">', page)
        self.assertNotIn("style=", page)

    def test_record_writes_the_days_logs(self):
        data = os.path.join(self.repo, "data")
        hl_path, fc_path = os.path.join(data, "headlines.json"), os.path.join(data, "forecasts.csv")
        # empty both logs; record.py must write the newest snapshot's forecasts and headlines into them
        with open(hl_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("{}\n")
        with open(fc_path, encoding="utf-8") as f:
            header = f.readline()
        with open(fc_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(header)
        r = self.run_py(os.path.join(self.repo, "record.py"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        snapshot = r.stdout.strip().rsplit(" ", 1)[-1]
        with open(hl_path, encoding="utf-8") as f:
            self.assertEqual(list(json.load(f)), [snapshot])
        with open(fc_path, newline="", encoding="utf-8") as f:
            built = [row["built"] for row in csv.DictReader(f)]
        self.assertTrue(built)
        self.assertEqual(set(built), {snapshot})

    def test_record_help_writes_nothing(self):
        data = os.path.join(self.repo, "data")
        before = tree_hashes(data)
        r = self.run_py(os.path.join(self.repo, "record.py"), "--help")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("usage: record.py", r.stdout)
        self.assertNotIn("record: wrote", r.stdout)
        self.assertEqual(tree_hashes(data), before, "record.py --help changed data/")


if __name__ == "__main__":
    unittest.main()
