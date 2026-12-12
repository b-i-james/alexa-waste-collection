import hashlib
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import boto3
from botocore.exceptions import ClientError

from backend.service import WasteService, paid
from backend.store import DynamoStore

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
CODE = '0123456789ABCDEFGHJK'
KEY = 'gift-code#' + hashlib.sha256(CODE.encode()).hexdigest()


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
        self.app = WasteService(self.store, None, gift_codes_enabled=True)

    def test_redeem_and_entitlement_expiry_and_clear(self):
        until = self.app.redeem_code('user', '0123-4567-89ab-cdef-ghjk', NOW)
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
        for code in ('0' * 19, 'O' * 20, '0' * 20 + '!', '0' * 100):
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

    def test_resource_client_serializes_native_transaction_values(self):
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
