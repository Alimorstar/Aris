"""Windows 检查脚本输出编码回归。"""

import os
import subprocess
import sys
import unittest
from pathlib import Path


class CheckOutputTest(unittest.TestCase):
    def test_check_scripts_write_utf8_even_under_legacy_code_page(self):
        root = Path(__file__).resolve().parents[2]
        env = dict(os.environ, PYTHONIOENCODING='cp1252')
        for args in (('tools/docs_check.py',), ('tools/size_check.py', 'aris2/models.py')):
            with self.subTest(script=args[0]):
                result = subprocess.run([sys.executable, '-B', *args], cwd=root,
                                        env=env, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr.decode('ascii', 'replace'))
                self.assertIn('通过', result.stdout.decode('utf-8'))
