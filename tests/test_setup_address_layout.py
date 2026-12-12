import json
from pathlib import Path
import unittest


DOCUMENT = Path('backend/settings.apl.json')


class SetupAddressLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(DOCUMENT.read_text())
        cls.form = cls.document['mainTemplate']['items'][0]['item']['items'][1]['item']
        cls.setup = next(node for node in cls.form['items'] if node.get('when') == '${!settings.alertOnly && settings.setupStep}')
        cls.nodes = cls.setup['items']

    def test_address_step_collects_full_address_with_contract_ids(self):
        address_entry = "${settings.setupStep == 'address' && !environment.disallowEditText}"
        fields = [node for node in self.nodes if node.get('type') == 'Field' and node.get('when') == address_entry]
        self.assertEqual([field['id'] for field in fields], ['setupStreet', 'setupCity', 'setupState', 'setupZip'])
        self.assertEqual([field['field'] for field in fields], ['setupStreet', 'setupCity', 'setupState', 'setupZip'])
        submit = next(node for node in self.nodes if node.get('label') == 'Continue' and node.get('when') == address_entry)
        self.assertEqual(submit['eventArguments'], ['settings:setup-address'])
        self.assertEqual(submit['components'], ['setupStreet', 'setupCity', 'setupState', 'setupZip'])

    def test_address_step_has_optional_device_address_and_manual_fallback(self):
        device = next(node for node in self.nodes if node.get('label') == 'Use Alexa saved address')
        self.assertEqual(device['when'], "${settings.setupStep == 'address' && settings.setupUseDeviceAddress}")
        self.assertEqual(device['eventArguments'], ['settings:setup-address-device'])
        self.assertNotIn('components', device)
        manual = next(node for node in self.nodes if node.get('label') == 'Create a manual schedule')
        self.assertEqual(manual['eventArguments'], ['settings:setup-skip-address'])
        self.assertNotIn('components', manual)

    def test_setup_options_are_only_rendered_on_selection_steps_and_details_remain_dynamic(self):
        options = next(node for node in self.nodes if node.get('data') == '${settings.setupOptions || []}')
        self.assertEqual(options['when'], "${settings.setupStep == 'country' || settings.setupStep == 'region' || settings.setupStep == 'provider'}")
        self.assertEqual(options['items'][0]['eventArguments'], "${['settings:setup-select', settings.setupStep, data.id]}")
        fields = next(node for node in self.nodes if node.get('data') == '${settings.setupFields || []}')
        self.assertEqual(fields['when'], "${settings.setupStep == 'details' && !environment.disallowEditText}")
        self.assertEqual(fields['items'][0]['field'], "${'SetupField' + index}")
        legacy_device = next(node for node in self.nodes if node.get('label') == 'Use Alexa device address')
        self.assertEqual(legacy_device['when'], "${settings.setupUseDeviceAddress && settings.setupStep == 'details'}")
        self.assertEqual(legacy_device['eventArguments'], "${['settings:setup-device', settings.setupProvider]}")

    def test_back_cancel_and_address_issue_recovery_remain_available(self):
        back = next(node for node in self.nodes if node.get('label') == 'Back')
        self.assertEqual(back['eventArguments'], ['settings:setup-back'])
        self.assertEqual(back['when'], "${settings.setupStep != 'country'}")
        cancel = next(node for node in self.nodes if node.get('label') == 'Keep current provider')
        self.assertEqual(cancel['eventArguments'], ['settings:setup-cancel'])
        issue = next(node for node in self.nodes if node.get('when') == "${settings.setupStep == 'address' && (settings.setupAddressIssue || settings.addressIssue)}")
        self.assertIn('Allow Device Address in the Alexa app', issue['text'])
        self.assertIn('Enter your U.S. collection address below', issue['text'])


if __name__ == '__main__':
    unittest.main()
