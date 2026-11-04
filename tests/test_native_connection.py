import base64
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('native_link', Path(__file__).resolve().parents[1] / 'tools/link_native_connection.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class NativeConnectionTests(unittest.TestCase):
    def test_link_copies_only_wrapped_owner_credential_and_never_overwrites_source(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'desktop.json'
            destination = Path(root) / 'coding/connection.json'
            data = dict(port=15000, controller_token_dpapi=base64.b64encode(b'opaque-test-wrapped-blob').decode(), worker_token_dpapi='do-not-copy')
            original = json.dumps(data)
            source.write_text(original, encoding='utf-8')
            module.link(source, destination)
            self.assertEqual({'port', 'controller_token_dpapi'}, set(json.loads(destination.read_text())))
            self.assertEqual(original, source.read_text())
            with self.assertRaises(FileExistsError): module.link(source, destination)
            self.assertNotIn('do-not-copy', destination.read_text())

    def test_link_refuses_raw_or_invalid_credentials_and_same_source_target(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'connection.json'
            source.write_text(json.dumps(dict(port=15000, token='raw-value')), encoding='utf-8')
            with self.assertRaises(ValueError): module.link(source, source)
            with self.assertRaises(ValueError): module.link(source, Path(root) / 'other/connection.json')
            self.assertFalse((Path(root) / 'other/connection.json').exists())
