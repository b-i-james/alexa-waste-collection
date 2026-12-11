import json
from pathlib import Path
import unittest


DOCUMENT = Path('backend/settings.apl.json')


class SettingsLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(DOCUMENT.read_text())
        cls.root = cls.document['mainTemplate']['items'][0]
        cls.shell = cls.root['item']
        cls.header, cls.scroll = cls.shell['items']
        cls.form = cls.scroll['item']
        cls.items = cls.form['items']
        cls.address = next(node for node in cls.items if node.get('type') == 'Container' and node.get('when') == '${!settings.alertOnly}')

    def test_close_is_pinned_above_scroll_and_finishes_apl(self):
        close, = [node for node in self.header['items'] if node.get('accessibilityLabel') == 'Close settings']
        self.assertEqual(self.shell['type'], 'Container')
        self.assertEqual(self.scroll['type'], 'ScrollView')
        self.assertEqual(self.scroll['grow'], 1)
        self.assertGreaterEqual(int(close['height'].removesuffix('dp')), 48)
        self.assertEqual(close['role'], 'button')
        self.assertEqual(close['onPress'], [{'type': 'Finish'}])
        self.assertEqual(close['item']['item']['text'], 'Close')

    def test_manual_address_and_device_lookup_remain_available_and_ordered_first(self):
        self.assertIs(self.items[0], self.address)
        field = next(node for node in self.address['items'] if node.get('label') == 'Seattle street address')
        manual = next(node for node in self.address['items'] if node.get('label') == 'Look up typed address')
        device = next(node for node in self.address['items'] if node.get('label') == 'Use Alexa device address')
        self.assertEqual(field['field'], 'DraftAddress')
        self.assertEqual(manual['eventArguments'], "${['settings:manual', DraftAddress]}")
        self.assertEqual(device['eventArguments'], ['settings:device'])
        self.assertLess(self.address['items'].index(device), self.address['items'].index(field))
        self.assertEqual(field['initial'], '')
        self.assertEqual(manual['pendingLabel'], 'Looking up address…')
        self.assertEqual(device['pendingLabel'], 'Looking up address…')

    def test_cloud_actions_show_local_progress_and_allow_retry(self):
        action = self.document['layouts']['Action']['item']
        start, retry, submit = action['onPress']
        self.assertIn({'name': 'PendingSettingsAction', 'value': ''}, self.form['bind'])
        self.assertEqual(start, {
            'type': 'SetValue',
            'componentId': 'settingsForm',
            'property': 'PendingSettingsAction',
            'value': '${eventArguments[0]}',
        })
        self.assertEqual(action['disabled'], "${PendingSettingsAction != ''}")
        self.assertIn('pendingLabel', action['item']['item']['text'])
        self.assertEqual(submit, {'type': 'SendEvent', 'arguments': '${eventArguments}'})
        self.assertEqual(retry['type'], 'Sequential')
        self.assertEqual(retry['sequencer'], 'settingsRetry')
        self.assertEqual(retry['commands'], [{**start, 'delay': 10000, 'value': ''}])

    def test_device_address_issue_guidance_covers_each_backend_classification(self):
        issue_nodes = {node['when'].split("== '")[1].split("'")[0]: node for node in self.address['items'] if node.get('when', '').startswith('${settings.addressIssue ==')}
        self.assertEqual(set(issue_nodes), {'permission', 'missing', 'unsupported'})
        self.assertIn('More > Alexa Privacy > Manage Skill Permissions > Device Address', issue_nodes['permission']['text'])
        self.assertIn('Devices > this Show > Device Settings > Device Location', issue_nodes['missing']['text'])
        self.assertIn('Allow Garbage Day', issue_nodes['permission']['text'])
        self.assertIn('type your address below', issue_nodes['permission']['text'])
        self.assertIn('no saved address', issue_nodes['missing']['text'])
        self.assertIn('Seattle, US', issue_nodes['unsupported']['text'])
        self.assertIn('Seattle street address', issue_nodes['unsupported']['text'])

    def test_guidance_and_lookup_results_precede_address_entry(self):
        nodes = self.address['items']
        field_index = next(i for i, node in enumerate(nodes) if node.get('field') == 'DraftAddress')
        notice_index = next(i for i, node in enumerate(nodes) if node.get('text') == '${settings.notice}')
        self.assertLess(notice_index, field_index)
        for index, node in enumerate(nodes):
            if node.get('when', '').startswith('${settings.addressIssue =='):
                self.assertLess(index, field_index)
                self.assertNotIn('maxLines', node)
        text = ' '.join(node.get('text', '') for node in nodes)
        self.assertIn('Seattle only.', text)
        self.assertIn('Seattle Public Utilities', text)
        self.assertIn("don't keep the full address", text)
        self.assertIn('allow Device Address for Garbage Day', text)

    def test_setup_hides_secondary_controls_until_a_pickup_exists(self):
        nodes = self.address['items']
        premium = next(node for node in nodes if 'settings.premium &&' in node.get('when', ''))
        clear = next(node for node in nodes if node.get('accessibilityLabel') == 'Clear saved settings')
        self.assertIn('settings.pickupId', premium['when'])
        self.assertEqual(clear['when'], '${settings.pickupId}')
        self.assertTrue(any(node.get('when') == '${settings.notice && settings.alertOnly}' for node in self.items))

    def test_actions_and_fields_have_readable_contrast_and_touch_targets(self):
        action = self.document['layouts']['Action']['item']
        self.assertGreaterEqual(int(action['height'].removesuffix('dp')), 48)
        self.assertEqual(action['item']['backgroundColor'], '#BCEFCF')
        self.assertEqual(action['item']['item']['color'], '#142620')
        self.assertEqual(action['item']['item']['paddingRight'], '16dp')
        field = self.document['layouts']['Field']['item']['items'][1]
        self.assertGreaterEqual(int(field['height'].removesuffix('dp')), 48)
        self.assertEqual(field['type'], 'Frame')
        self.assertEqual(field['backgroundColor'], '#213D31')
        self.assertEqual(field['item']['color'], '#F5FAF1')
        self.assertEqual(field['item']['type'], 'EditText')
        title = self.header['items'][0]
        self.assertEqual(title['shrink'], 1)
        self.assertNotIn('width', title)

    def test_settings_and_existing_event_contracts_are_preserved(self):
        serialized = json.dumps(self.address)
        self.assertIn('settings:preferences', serialized)
        self.assertIn('settings:clear', serialized)
        self.assertIn('Confirm clear settings', serialized)
        self.assertTrue(any(node.get('when') == "${settings.status == 'active'}" and node.get('label') == 'Mark done' for node in self.items))
        self.assertEqual(self.document['version'], '1.9')

    def test_settings_use_garbage_day_branding(self):
        title = next(node for node in self.header['items'] if node.get('type') == 'Text')
        self.assertEqual(title['text'], 'Garbage Day')


if __name__ == '__main__':
    unittest.main()
