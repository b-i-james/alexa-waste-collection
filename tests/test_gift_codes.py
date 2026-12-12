import hashlib
import hmac
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import Mock

from backend.service import WasteService, paid
from backend.store import DynamoStore

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
CODE = '01234567'
SECRET = 'ab' * 32
KEY = 'gift-code#' + hmac.new(bytes.fromhex(SECRET), CODE.encode(), hashlib.sha256).hexdigest()


class ClientError(Exception):
    def __init__(self, response, operation):
        super().__init__(operation)
        self.response = response


class MemoryStore:
    def __init__(self):
        self.rows = {'user': {'userId': 'user', 'revision': 1}, KEY: {'userId': KEY, 'giftState': 'available'}}

    def get(self, key):
        return deepcopy(self.rows.get(key, {'userId': key, 'revision': 0}))

    def put(self, current, updated):
        if self.rows[current["userId"]]["revision"] != current["revision"]:
            return False
        self.rows[current["userId"]] = updated | {"revision": current["revision"] + 1}
        return True

    def redeem_gift(self, current, key, until):
        if self.rows['user']['revision'] != current['revision'] or self.rows.get(key, {}).get('giftState') != 'available':
            return False
        self.rows['user'] = current | {'revision': current['revision'] + 1, 'complimentaryUntil': until}
        self.rows[key]['giftState'] = 'used'
        return True


class GiftTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.app = WasteService(self.store, None, gift_codes_enabled=True, gift_code_key=SECRET)

    def test_redeem_and_entitlement_expiry_and_clear(self):
        until = self.app.redeem_code('user', '0123-4567', NOW)
        self.assertEqual(until, (NOW + timedelta(days=365)).isoformat())
        self.assertTrue(paid(self.store.get('user'), NOW))
        self.assertFalse(paid(self.store.get('user'), NOW + timedelta(days=365)))
        self.app.clear_settings('user')
        self.assertEqual(self.store.get('user')['complimentaryUntil'], until)
        self.assertEqual(self.store.get(KEY)['giftState'], 'used')
        self.store.rows['user'].pop('complimentaryUntil')
        with self.assertRaisesRegex(ValueError, 'already been used'):
            self.app.redeem_code('user', CODE, NOW)

    def test_rejects_invalid_disabled_active_and_stale(self):
        for code in ('0' * 7, 'O' * 8, '0' * 8 + '!', '0' * 100):
            with self.assertRaises(ValueError):
                self.app.redeem_code('user', code, NOW)
        self.app.gift_codes_enabled = False
        with self.assertRaises(ValueError):
            self.app.redeem_code('user', CODE, NOW)
        self.app.gift_codes_enabled = True
        self.store.rows['user']['paidUntil'] = (NOW + timedelta(days=1)).isoformat()
        with self.assertRaisesRegex(ValueError, 'already has active'):
            self.app.redeem_code('user', CODE, NOW)
        self.store.rows['user'].pop('paidUntil')
        self.store.rows['user']['disabled'] = True
        with self.assertRaisesRegex(ValueError, 'expired'):
            self.app.redeem_code('user', CODE, NOW)
        self.assertEqual(self.store.get(KEY)['giftState'], 'available')

    def test_rate_limit_persists_through_clear_and_resets(self):
        for _ in range(5):
            with self.assertRaisesRegex(ValueError, 'invalid or has already been used'):
                self.app.redeem_code('user', '1111-1111', NOW)
        self.app.clear_settings('user')
        with self.assertRaisesRegex(ValueError, 'Too many'):
            self.app.redeem_code('user', CODE, NOW)
        self.assertEqual(self.store.get(KEY)['giftState'], 'available')
        self.app.redeem_code('user', CODE, NOW + timedelta(minutes=15))

    def test_invalid_key_disables_redemption(self):
        for key in ('', 'ab' * 31, 'zz' * 32):
            app = WasteService(self.store, None, gift_codes_enabled=True, gift_code_key=key)
            self.assertFalse(app.gift_codes_enabled)
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                app.redeem_code('user', CODE, NOW)

    def test_entitlement_and_format_checks_do_not_consume_attempt(self):
        with self.assertRaises(ValueError):
            self.app.redeem_code('user', 'bad', NOW)
        self.store.rows['user']['paidUntil'] = (NOW + timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            self.app.redeem_code('user', CODE, NOW)
        self.assertNotIn('giftCodeAttempts', self.store.get('user'))

    def test_concurrent_clear_is_fenced(self):
        original = self.store.redeem_gift
        def race(current, key, until):
            self.store.rows['user']['revision'] += 1
            self.store.rows['user']['settingsGeneration'] = 1
            return original(current, key, until)
        self.store.redeem_gift = race
        with self.assertRaisesRegex(ValueError, 'cleared'):
            self.app.redeem_code('user', CODE, NOW)
        self.assertEqual(self.store.get(KEY)['giftState'], 'available')

    def test_storage_errors_are_sanitized(self):
        error = ClientError({'Error': {'Code': 'TransactionCanceledException',
                                      'Message': 'sensitive backend detail'},
                             'CancellationReasons': [{'Code': 'TransactionConflict'}]},
                            'TransactWriteItems')
        self.store.redeem_gift = Mock(side_effect=error)
        with self.assertRaisesRegex(RuntimeError, r'^Could not redeem the code\. Please try again\.$') as raised:
            self.app.redeem_code('user', CODE, NOW)
        self.assertIsNone(raised.exception.__cause__)
        self.assertEqual(self.store.get(KEY)['giftState'], 'available')

    def test_storage_read_errors_are_sanitized(self):
        self.store.get = Mock(side_effect=OSError('sensitive backend detail'))
        with self.assertRaisesRegex(RuntimeError, '^Could not redeem the code'):
            self.app.redeem_code('user', CODE, NOW)

    @unittest.skipUnless(find_spec("boto3"), "optional boto3 wire serialization check")
    def test_resource_client_serializes_native_transaction_values(self):
        import boto3

        resource = boto3.resource('dynamodb', region_name='us-east-1', aws_access_key_id='x', aws_secret_access_key='x')
        table = resource.Table('gift-test')
        captured = {}
        def capture(params, **kwargs):
            captured.update(params)
            raise RuntimeError('captured')
        table.meta.client.meta.events.register('before-call.dynamodb.TransactWriteItems', capture)
        with self.assertRaisesRegex(RuntimeError, 'captured'):
            DynamoStore(table).redeem_gift({'userId': 'user', 'revision': 1}, KEY, 'end')
        import json
        transaction = json.loads(captured['body'])['TransactItems']
        self.assertEqual(transaction[0]['Put']['Item']['revision'], {'N': '2'})
        self.assertEqual(transaction[1]['Update']['Key']['userId'], {'S': KEY})
        self.assertEqual(transaction[1]['Update']['ExpressionAttributeValues'][':available'], {'S': 'available'})

    def test_transaction_only_handles_conditional_failures(self):
        client = Mock()
        table = SimpleNamespace(name='test', meta=SimpleNamespace(client=client))
        store = DynamoStore(table)
        client.transact_write_items.side_effect = ClientError({'Error': {'Code': 'TransactionCanceledException'}, 'CancellationReasons': [{'Code': 'ConditionalCheckFailed'}, {'Code': 'None'}]}, 'TransactWriteItems')
        self.assertFalse(store.redeem_gift({'userId': 'user', 'revision': 1}, KEY, 'end'))
        client.transact_write_items.side_effect = ClientError({'Error': {'Code': 'TransactionCanceledException'}, 'CancellationReasons': [{'Code': 'TransactionConflict'}]}, 'TransactWriteItems')
        with self.assertRaises(ClientError):
            store.redeem_gift({'userId': 'user', 'revision': 1}, KEY, 'end')
