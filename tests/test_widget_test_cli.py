import json
import os
import tempfile
import unittest
from unittest.mock import patch

from scripts import widget_test


class WidgetTestCliTests(unittest.TestCase):
    def test_private_identity_file_hashes_without_exposing_ids(self):
        with tempfile.NamedTemporaryFile(mode="w") as identity:
            json.dump({"userId": "synthetic-user", "deviceId": "synthetic-device"}, identity)
            identity.flush()
            with patch.object(widget_test, "invoke", return_value={"status": "pairing"}) as invoke:
                self.assertEqual(widget_test.main(["pair", "--identity-file", identity.name]), 0)
            digest = invoke.call_args.args[2]
            self.assertEqual(len(digest), 64)
            self.assertNotIn("synthetic", digest)

    def test_pair_requires_private_identity_and_non_pair_rejects_it(self):
        with tempfile.NamedTemporaryFile(mode="w") as identity:
            json.dump({"userId": "u", "deviceId": "d"}, identity)
            identity.flush()
            os.chmod(identity.name, 0o644)
            self.assertEqual(widget_test.main(["pair", "--identity-file", identity.name]), 1)
            self.assertEqual(widget_test.main(["pair"]), 1)
            self.assertEqual(widget_test.main(["status", "--identity-file", identity.name]), 1)
