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
        self.assertGreaterEqual(int(close['height'].removesuffix('dp')), 44)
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
        self.assertLess(self.address['items'].index(manual), self.address['items'].index(device))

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
