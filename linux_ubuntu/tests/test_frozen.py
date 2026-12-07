"""Portable startup must invoke the executable, never inject Python -c into it."""
import sys
import unittest
from unittest.mock import patch
from linklab.services.settings import AutostartService


class FrozenTests(unittest.TestCase):
    def test_frozen_startup_uses_only_background_argument(self):
        for executable, target in ((r"C:\Program Files\LinkLab\LinkLabQt.exe", "win32"),
                                   ("/home/user/device tools/LinkLabQt", "linux")):
            with self.subTest(target=target), patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", executable):
                service = AutostartService(platform=target, test_mode=True)
                self.assertEqual(service.command(), [executable, "--background"])


if __name__ == "__main__":
    unittest.main()
