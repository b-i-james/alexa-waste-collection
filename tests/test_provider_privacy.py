import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from provider_privacy import ProviderConfigCipher, ProviderConfigError


class FakeKMS:
    def __init__(self):
        self.calls = []
        self.entries = {}

    def encrypt(self, **kwargs):
        self.calls.append(kwargs)
        self.entries[b"opaque"] = (kwargs["Plaintext"], kwargs["EncryptionContext"])
        return {"CiphertextBlob": b"opaque"}

    def decrypt(self, **kwargs):
        self.calls.append(kwargs)
        plaintext, context = self.entries[kwargs["CiphertextBlob"]]
        if kwargs["EncryptionContext"] != context:
            raise ValueError("sensitive provider response 123 Main Street")
        return {"Plaintext": plaintext}


class ProviderPrivacyTests(unittest.TestCase):
    def test_round_trip_and_bound_context(self):
        kms = FakeKMS()
        cipher = ProviderConfigCipher(kms, "key-arn")
        config = {"address": "123 Main Street", "token": "secret"}
        encrypted = cipher.encrypt("household-id", "provider", config)
        self.assertEqual(cipher.decrypt("household-id", "provider", encrypted), config)
        self.assertEqual(kms.calls[0]["EncryptionContext"], kms.calls[1]["EncryptionContext"])
        self.assertNotIn("household-id", repr(kms.calls[0]["EncryptionContext"]))
        self.assertNotIn("123 Main Street", repr(kms.calls[0]["EncryptionContext"]))
        self.assertEqual(kms.calls[1]["KeyId"], "key-arn")
        for user, provider in [("another", "provider"), ("household-id", "another")]:
            with self.assertRaises(ProviderConfigError) as caught:
                cipher.decrypt(user, provider, encrypted)
            self.assertNotIn("123 Main Street", str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)
            self.assertTrue(caught.exception.__suppress_context__)

    def test_invalid_inputs_and_kms_failures_are_generic(self):
        cipher = ProviderConfigCipher(FakeKMS(), "key")
        for call in [lambda: cipher.encrypt("user", "provider", {"x": object()}),
                     lambda: cipher.encrypt("user", "provider", []),
                     lambda: cipher.decrypt("user", "provider", "not base64!"),
                     lambda: cipher.decrypt("", "provider", base64.b64encode(b"opaque"))]:
            with self.assertRaises(ProviderConfigError) as caught:
                call()
            self.assertNotIn("secret", str(caught.exception))

    def test_rejects_non_object_plaintext(self):
        kms = FakeKMS()
        kms.entries[b"opaque"] = (b"[]", ProviderConfigCipher._context("user", "provider"))
        with self.assertRaises(ProviderConfigError):
            ProviderConfigCipher(kms, "key").decrypt("user", "provider", "b3BhcXVl")


if __name__ == "__main__":
    unittest.main()
