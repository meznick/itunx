"""Run the JavaScript interaction tests as part of unittest discovery."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('node'), 'Node.js is required for frontend tests')
class FrontendTests(unittest.TestCase):
    def test_explorer_interactions(self):
        scripts = sorted(Path(__file__).parent.glob('test_*.cjs'))
        self.assertTrue(scripts, 'No frontend test files found')
        result = subprocess.run([shutil.which('node'), '--test', *map(str, scripts)], text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
