import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autodetect
import game_framework
import vault


class PrivacyTests(unittest.TestCase):
    def test_geo_lookup_never_sends_destination_over_http(self):
        for lookup in (autodetect.geolocate_ip, game_framework.geolocate_ip):
            with self.subTest(lookup=lookup), patch('game_framework.geo.resolve_location_from_ptr', return_value=None), \
                 patch('urllib.request.OpenerDirector.open', side_effect=OSError) as request:
                self.assertIsNone(lookup('1.1.1.1'))
                self.assertEqual([call.args[0].full_url for call in request.call_args_list], ['https://ipwho.is/1.1.1.1'])

    def test_vault_refuses_unprotected_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'credentials.dat'
            path.write_bytes(b'{"v":2,"scheme":"plain","data":"WyJ1IiwicCJd"}')
            with self.assertRaises(ValueError):
                vault.read(path)

    def test_no_plaintext_fallback_outside_windows(self):
        with tempfile.TemporaryDirectory() as tmp, patch('sys.platform', 'linux'):
            path = Path(tmp) / 'credentials.dat'
            with self.assertRaises(OSError):
                vault.save(vault.Login('test', 'synthetic'), path)
            self.assertFalse(path.exists())
