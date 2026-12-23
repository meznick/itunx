"""Run the JavaScript interaction tests as part of unittest discovery."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('node'), 'Node.js is required for frontend tests')
class FrontendTests(unittest.TestCase):
    def test_explorer_interactions(self):
        script = Path(__file__).with_name('test_explorer_frontend.cjs')
        result = subprocess.run([shutil.which('node'), str(script)], text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
