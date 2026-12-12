"""Encrypt household provider lookup configuration with an injected KMS client."""

import base64
import hashlib
import json


class ProviderConfigError(Exception):
    """Provider configuration could not be protected or opened."""


class ProviderConfigCipher:
    def __init__(self, kms, key_id):
        self.kms = kms
        self.key_id = key_id

    @staticmethod
    def _context(user_id, provider_id):
        if not isinstance(user_id, str) or not user_id or not isinstance(provider_id, str) or not provider_id:
            raise ValueError("invalid encryption context")
        return {
            "application": "alexa-waste-collection",
            "provider": provider_id,
            "household": hashlib.sha256(user_id.encode("utf-8")).hexdigest(),
        }

    def encrypt(self, user_id, provider_id, values):
        try:
            if not isinstance(values, dict):
                raise ValueError("invalid provider configuration")
            plaintext = json.dumps(values, separators=(",", ":"), allow_nan=False).encode("utf-8")
            result = self.kms.encrypt(KeyId=self.key_id, Plaintext=plaintext,
                                      EncryptionContext=self._context(user_id, provider_id))
            return base64.b64encode(result["CiphertextBlob"]).decode("ascii")
        except Exception:
            raise ProviderConfigError("Unable to protect provider configuration") from None

    def decrypt(self, user_id, provider_id, ciphertext):
        try:
            blob = base64.b64decode(ciphertext, validate=True)
            result = self.kms.decrypt(KeyId=self.key_id, CiphertextBlob=blob,
                                      EncryptionContext=self._context(user_id, provider_id))
            values = json.loads(result["Plaintext"].decode("utf-8"))
            if not isinstance(values, dict):
                raise ValueError("invalid provider configuration")
            return values
        except Exception:
            raise ProviderConfigError("Unable to open provider configuration") from None
