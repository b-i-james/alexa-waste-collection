import hashlib
import hmac
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import issue_gift_codes as issuer


class FakeDynamo:
    def __init__(self):
        self.rows = {}
        self.timeout = False

    def transact_write_items(self, TransactItems, ClientRequestToken):
        if any(item['Put']['Item']['userId']['S'] in self.rows for item in TransactItems):
            raise RuntimeError('conditional failure')
        for item in TransactItems:
            row = item['Put']['Item']
            self.rows[row['userId']['S']] = row
        if self.timeout:
            raise TimeoutError('uncertain')

    def get_item(self, TableName, Key, ConsistentRead):
        return {'Item': self.rows.get(Key['userId']['S'])}


class GiftIssuerTests(unittest.TestCase):
    def test_generate_secure_file_and_resume_after_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'codes.txt'
            issuer.create_file(path, 100)
            codes = path.read_text().splitlines()
            self.assertEqual(len(codes), 100)
            self.assertEqual(len(set(codes)), 100)
            self.assertTrue(all(issuer.CODE_RE.fullmatch(code) for code in codes))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                issuer.create_file(path, 100)
            db = FakeDynamo()
            db.timeout = True
            with self.assertRaises(TimeoutError):
                issuer.seed(db, 'table', codes, b'k' * 32)
            db.timeout = False
            self.assertEqual(issuer.seed(db, 'table', codes, b'k' * 32), 100)
            self.assertEqual(len(db.rows), 100)
            for code in codes:
                key = 'gift-code#' + hmac.new(b'k' * 32, code.replace('-', '').encode('ascii'), hashlib.sha256).hexdigest()
                self.assertEqual(db.rows[key], {'userId': {'S': key}, 'giftState': {'S': 'available'}})

    def test_partial_or_changed_inventory_fails_closed(self):
        codes = ['0123-4567', 'MNPQ-RSTV']
        db = FakeDynamo()
        key = issuer.inventory_key(codes[0], b'k' * 32)
        db.rows[key] = {'userId': {'S': key}, 'giftState': {'S': 'redeemed'}}
        with self.assertRaises(RuntimeError):
            issuer.seed(db, 'table', codes, b'k' * 32)
        self.assertEqual(len(db.rows), 1)

    def test_secret_file_permissions_and_hex_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'key.txt'
            path.write_text('AB' * 32 + '\n')
            os.chmod(path, 0o600)
            self.assertEqual(issuer.read_secret(path), bytes.fromhex('AB' * 32))
            os.chmod(path, 0o644)
            with self.assertRaises(ValueError):
                issuer.read_secret(path)
            os.chmod(path, 0o600)
            path.write_text('bad')
            with self.assertRaises(ValueError):
                issuer.read_secret(path)

    def test_rejects_insecure_or_in_git_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'codes.txt'
            path.write_text('0123-4567\n')
            os.chmod(path, 0o644)
            with self.assertRaises(ValueError):
                issuer.read_file(path)
        with self.assertRaises(ValueError):
            issuer.create_file(Path(__file__).resolve().parent / 'codes.txt', 100)


if __name__ == '__main__':
    unittest.main()
