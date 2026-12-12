import unittest
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import Mock

from backend.service import WasteService


class Store:
    def __init__(self):
        self.records = {
            'alice': {'userId': 'alice', 'revision': 1, 'devices': ['show'],
                      'profile': {'providerConfig': 'encrypted address'}, 'setupByDevice': {'show': {'address': 'private'}}},
            'bob': {'userId': 'bob', 'revision': 1, 'devices': ['other'], 'profile': {'premCode': 'private'}},
            'widget-test-control': {'userId': 'widget-test-control', 'revision': 1,
                                    'target': {'userId': 'alice', 'deviceId': 'show'}, 'test': {'state': 'test'}},
        }
        self.locked = False

    def get(self, key):
        return deepcopy(self.records.get(key, {'userId': key, 'revision': 0}))

    def put(self, old, new):
        if self.get(old['userId'])['revision'] != old['revision']:
            return False
        self.records[old['userId']] = deepcopy(new | {'revision': old['revision'] + 1})
        return True

    def try_acquire_delivery(self, user_id):
        if self.locked:
            return None
        self.locked = True
        return 'lease'

    def release_delivery(self, user_id, lease):
        self.locked = False

    def try_acquire_provider(self, user_id):
        return None if getattr(self, "provider_locked", False) else "provider-lease"

    def release_provider(self, user_id, token):
        assert token == "provider-lease"

    def acquire_tick(self, now, phase="delivery"):
        return True

    def users(self, phase, can_continue, eligible):
        current = self.get('alice')
        return [current] if can_continue() and eligible(current) else []


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.app = WasteService(self.store, Mock(side_effect=lambda devices, state: devices), widget_tests=True)

    def test_not_persisted_deletes_personal_data_and_fences_old_callbacks(self):
        old = self.store.get('alice')
        self.app.skill_disabled('alice', 'NOT_PERSISTED', '2026-12-11T00:00:00Z')
        self.assertEqual(set(self.store.get('alice')), {'userId', 'revision', 'erased', 'lifecycleAt'})
        self.assertFalse(self.store.put(old, old))
        self.app.register('alice', 'show', True)
        self.assertEqual(set(self.store.get('alice')), {'userId', 'revision', 'erased', 'lifecycleAt'})
        self.assertNotIn('target', self.store.get('widget-test-control'))
        self.assertIn('profile', self.store.get('bob'))

    def test_persisted_disables_delivery_and_older_enable_is_ignored(self):
        self.app.skill_disabled('alice', 'PERSISTED', '2026-12-11T00:00:00Z')
        self.assertIn('profile', self.store.get('alice'))
        self.assertTrue(self.store.get('alice')['disabled'])
        self.app.skill_enabled('alice', '2026-12-10T00:00:00Z')
        self.assertTrue(self.store.get('alice')['disabled'])
        self.app.skill_enabled('alice', '2026-12-12T00:00:00Z')
        self.assertNotIn('disabled', self.store.get('alice'))
        with self.assertRaises(ValueError):
            self.app.skill_disabled('alice', 'UNKNOWN', '2026-12-13T00:00:00Z')

    def test_new_enable_after_erasure_allows_only_newer_requests(self):
        self.app.erase_household('alice')
        floor = self.store.get('alice')['lifecycleAt']
        self.app.skill_enabled('alice', '2099-01-01T00:00:00Z')
        self.assertFalse(self.store.get('alice').get('erased'))
        self.assertFalse(self.app.accepts_request('alice', floor))
        self.assertFalse(self.app.accepts_request('alice', None))
        self.assertTrue(self.app.accepts_request('alice', '2099-01-02T00:00:00Z'))
        self.assertTrue(self.app.accepts_request('bob', None))

    def test_inflight_request_cannot_write_after_erase_and_reenable(self):
        self.assertTrue(self.app.authorize_request('alice', '2026-12-01T00:00:00Z'))
        other = WasteService(self.store, Mock(side_effect=lambda devices, state: devices), widget_tests=True)
        other.erase_household('alice')
        other.skill_enabled('alice', '2099-01-01T00:00:00Z')
        self.app.register('alice', 'show', True)
        self.assertNotIn('devices', self.store.get('alice'))

    def test_erase_fails_when_delivery_is_in_flight(self):
        self.store.locked = True
        with self.assertRaises(RuntimeError):
            self.app.erase_household('alice')
        self.assertIn('profile', self.store.get('alice'))

    def test_provider_activity_blocks_explicit_erase_and_defers_disable(self):
        self.store.provider_locked = True
        with self.assertRaisesRegex(RuntimeError, "provider update"):
            self.app.erase_household("alice")
        self.app.skill_disabled("alice", "NOT_PERSISTED", "2026-12-11T00:00:00Z")
        self.assertIn("pendingLifecycle", self.store.get("alice"))
        self.store.provider_locked = False
        self.app.tick(datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        self.assertTrue(self.store.get("alice")["erased"])

    def test_disable_is_saved_during_delivery_then_erased_by_scheduler(self):
        self.store.locked = True
        timestamp = '2026-12-11T00:00:00Z'
        self.app.skill_disabled('alice', 'NOT_PERSISTED', timestamp)
        self.assertFalse(self.app.accepts_request('alice', '2026-12-11T01:00:00Z'))
        self.assertIn('pendingLifecycle', self.store.get('alice'))
        self.store.locked = False
        self.app.tick(datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        self.assertEqual(set(self.store.get('alice')), {'userId', 'revision', 'erased', 'lifecycleAt'})
        self.assertNotIn('target', self.store.get('widget-test-control'))

    def test_failed_echo_cleanup_is_retained_and_retried(self):
        self.store.records['alice']['devices'] = ['show', 'kitchen']
        self.app.send_state.side_effect = lambda devices, state: ['show']
        result = self.app.erase_household('alice')
        record = self.store.get('alice')
        self.assertTrue(result)
        self.assertNotIn('profile', record)
        self.assertEqual(record['pendingEchoCleanup']['devices'], ['kitchen'])
        self.app.send_state.side_effect = lambda devices, state: devices
        self.app.tick(datetime.now(timezone.utc))
        self.assertNotIn('pendingEchoCleanup', self.store.get('alice'))

    def test_expired_echo_cleanup_is_removed_without_delivery(self):
        self.app.send_state.side_effect = OSError('offline')
        self.app.erase_household('alice')
        self.app.send_state.reset_mock()
        self.app.tick(datetime(2099, 1, 1, tzinfo=timezone.utc))
        self.app.send_state.assert_not_called()
        self.assertNotIn('pendingEchoCleanup', self.store.get('alice'))

    def test_reenable_cancels_pending_echo_cleanup(self):
        self.app.send_state.side_effect = OSError('offline')
        self.app.erase_household('alice')
        self.app.skill_enabled('alice', '2099-01-01T00:00:00Z')
        self.app.register('alice', 'show', True)
        self.app.send_state.reset_mock()
        self.app.tick(datetime(2099, 1, 2, tzinfo=timezone.utc))
        self.assertNotIn('pendingEchoCleanup', self.store.get('alice'))
        self.assertFalse(any(call.args[1].get('status') == 'setup' for call in self.app.send_state.call_args_list))

    def test_enable_queued_during_cleanup_wins_before_retry(self):
        def enable_during_send(devices, state):
            self.app.skill_enabled('alice', '2099-01-01T00:00:00Z')
            return []

        self.app.send_state.side_effect = enable_during_send
        self.app.erase_household('alice')
        self.assertEqual(self.store.get('alice')['pendingLifecycle']['action'], 'ENABLED')
        self.app.send_state.reset_mock()
        self.app.tick(datetime(2099, 1, 2, tzinfo=timezone.utc))
        self.app.send_state.assert_not_called()
        self.assertNotIn('pendingEchoCleanup', self.store.get('alice'))
        self.assertNotIn('erased', self.store.get('alice'))

    def test_explicit_delete_replaces_cached_reminder_without_retaining_device(self):
        self.app.erase_household('alice')
        self.app.send_state.assert_called_once_with(['show'], {'status': 'setup', 'addressConfigured': False})
        self.assertNotIn('devices', self.store.get('alice'))
