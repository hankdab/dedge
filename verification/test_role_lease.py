import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"source"))
from role_lease import hold_role, RoleBusy


class RoleLeaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def test_same_and_opposite_sources_blocked_until_shutdown(self):
        for active, next_source in (("mac", "windows"), ("windows", "mac")):
            with hold_role(self.directory, active):
                for requested in (active, next_source):
                    with self.assertRaises(RoleBusy), hold_role(self.directory, requested):
                        self.fail("duplicate session")
            with hold_role(self.directory, next_source):
                pass

    def test_start_failure_releases_lease(self):
        with self.assertRaisesRegex(RuntimeError, "startup failed"):
            with hold_role(self.directory, "mac"):
                raise RuntimeError("startup failed")
        with hold_role(self.directory, "windows"):
            pass

    def test_invalid_source_and_missing_directory_fail_closed(self):
        with self.assertRaises(ValueError), hold_role(self.directory, "unknown"):
            self.fail()
        with self.assertRaises(FileNotFoundError), hold_role(self.directory / "missing", "mac"):
            self.fail()
        self.assertEqual(list(self.directory.iterdir()), [])

    def child(self, program):
        return subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys, os\nfrom role_lease import hold_role, RoleBusy\n" + program,
             str(self.directory)],
            cwd=Path(__file__).resolve().parents[1]/"source", timeout=10, capture_output=True, text=True)

    def test_separate_process_cannot_switch(self):
        with hold_role(self.directory, "windows"):
            result = self.child("""
try:
    with hold_role(sys.argv[1], 'mac'):
        sys.exit(1)
except RoleBusy:
    sys.exit(0)
""")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_abnormal_exit_leaves_reusable_file(self):
        result = self.child("""
with hold_role(sys.argv[1], 'mac'):
    os._exit(23)
""")
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertTrue((self.directory / "dedge-session.lock").exists())
        with hold_role(self.directory, "windows"):
            pass


if __name__ == "__main__":
    unittest.main()
