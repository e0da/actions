import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


VERIFIER = Path(__file__).resolve().parents[1] / "tools/local-verification.py"


class LocalVerificationTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="local-verification-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "repo"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Verification fixture")
        self.git("config", "user.email", "verification@example.invalid")
        (self.root / ".gitleaks.toml").write_text(
            '[[rules]]\nid = "synthetic-verification-marker"\n'
            'description = "Synthetic fixture only"\n'
            'regex = \'verificationfixture[a-z]{8}\'\n'
        )
        (self.root / "tracked.txt").write_text("base\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.receipt_file = Path(scratch.name) / "receipt.json"
        self.command = [sys.executable, "-c", "assert open('tracked.txt').read() == 'candidate\\n'"]

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def commit(self, value, message):
        (self.root / "tracked.txt").write_text(value)
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def run_verifier(self, *options):
        return subprocess.run(
            [sys.executable, str(VERIFIER), "--base", self.base, *options, "--", *self.command],
            cwd=self.root, text=True, capture_output=True,
        )

    def test_receipt_binds_clean_tree_and_carries_a_history_only_change(self):
        first_head = self.commit("candidate\n", "first candidate")
        verified = self.run_verifier()
        self.assertEqual(verified.returncode, 0, verified.stderr)
        receipt = json.loads(verified.stdout)
        self.assertEqual(receipt["head"], first_head)
        self.assertEqual(receipt["tree"], self.git("rev-parse", "HEAD^{tree}"))
        self.assertTrue(receipt["clean"])
        self.receipt_file.write_text(verified.stdout)

        self.git("commit", "--amend", "-qm", "same tree, different history")
        carried = self.run_verifier("--carry", str(self.receipt_file))
        self.assertEqual(carried.returncode, 0, carried.stderr)
        self.assertEqual(json.loads(carried.stdout)["tested_head"], first_head)
        self.assertEqual(json.loads(carried.stdout)["head"], self.git("rev-parse", "HEAD"))

        self.commit("changed\n", "different tree")
        rejected = self.run_verifier("--carry", str(self.receipt_file))
        self.assertNotEqual(rejected.returncode, 0)
        self.assertFalse(rejected.stdout)

    def test_carry_scans_new_history_even_if_the_final_tree_matches(self):
        self.commit("candidate\n", "candidate")
        verified = self.run_verifier()
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.receipt_file.write_text(verified.stdout)

        self.git("reset", "--hard", self.base)
        self.commit("verificationfixtureabcdefgh\n", "synthetic scanner fixture")
        self.commit("candidate\n", "restore the exact candidate tree")
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}"), json.loads(verified.stdout)["tree"])
        rejected = self.run_verifier("--carry", str(self.receipt_file))
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("gitleaks exited", rejected.stderr)
        self.assertFalse(rejected.stdout)


if __name__ == "__main__":
    unittest.main()
