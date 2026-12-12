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
        cls.address = next(node for node in cls.items if node.get('type') == 'Container' and node.get('when') == '${!settings.alertOnly && !settings.setupStep && !settings.dataErased}')
        cls.setup = next(node for node in cls.items if node.get('type') == 'Container' and node.get('when') == '${!settings.alertOnly && settings.setupStep}')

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
        self.assertIn(self.address, self.items)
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
            'value': '${ActionKey}',
        })
        self.assertEqual(action['disabled'], "${PendingSettingsAction != ''}")
        self.assertIn('pendingLabel', action['item']['item']['text'])
        self.assertEqual(submit, {'type': 'SendEvent', 'arguments': '${eventArguments}', 'components': '${components}'})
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
        premium = next(node for node in nodes if node.get('type') == 'Container' and node.get('when') == '${settings.pickupId}')
        clear = next(node for node in nodes if node.get('accessibilityLabel') == 'Clear saved settings')
        self.assertEqual(premium['when'], '${settings.pickupId}')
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

    def test_country_first_setup_renders_provider_driven_options(self):
        options = next(node for node in self.setup['items'] if node.get('data') == '${settings.setupOptions || []}')
        self.assertEqual(options['data'], '${settings.setupOptions || []}')
        option = options['items'][0]
        self.assertEqual(option['label'], '${data.label}')
        self.assertEqual(option['eventArguments'], "${['settings:setup-select', settings.setupStep, data.id]}")
        self.assertEqual(self.address['when'], '${!settings.alertOnly && !settings.setupStep && !settings.dataErased}')
        headings = [node['text'] for node in self.setup['items'] if node.get('type') == 'Text']
        self.assertTrue(any("Choose your country" in text for text in headings))
        self.assertTrue(any("Choose your state or region" in text for text in headings))
        self.assertTrue(any("Choose your collection provider" in text for text in headings))

    def test_setup_details_collect_bounded_dynamic_fields_and_send_back(self):
        fields = next(node for node in self.setup['items'] if node.get('data') == '${settings.setupFields || []}')
        field = fields['items'][0]
        self.assertEqual(fields['data'], '${settings.setupFields || []}')
        self.assertEqual(field['label'], "${data.required ? data.label + ' (required)' : data.label}")
        self.assertEqual(field['hint'], "${data.hint || ''}")
        self.assertEqual(field['field'], "${'SetupField' + index}")
        self.assertEqual(field['id'], "${'setupField' + index}")
        save = next(node for node in self.setup['items'] if 'Check collection service' in node.get('label', ''))
        self.assertEqual(save['eventArguments'], "${['settings:setup-save', settings.setupProvider]}")
        self.assertEqual(save['components'], [f'setupField{i}' for i in range(12)])
        self.assertIn('Save manual schedule', save['label'])
        back = next(node for node in self.setup['items'] if node.get('label') == 'Back')
        self.assertEqual(back['eventArguments'], ['settings:setup-back'])
        self.assertEqual(back['when'], "${settings.setupStep != 'country'}")
        field_draft_names = {entry['name'] for entry in self.form['bind']}
        self.assertTrue({f'SetupField{i}' for i in range(12)} <= field_draft_names)
        action = self.document['layouts']['Action']['item']
        self.assertEqual(action['onPress'][-1], {'type': 'SendEvent', 'arguments': '${eventArguments}', 'components': '${components}'})

    def test_configured_settings_can_start_provider_setup_and_hide_seattle_actions(self):
        start = next(node for node in self.address['items'] if node.get('label') == 'Set up or change collection schedule')
        self.assertEqual(start['eventArguments'], ['settings:setup-start'])
        seattle_actions = [node for node in self.address['items'] if node.get('label') in {'Use Alexa device address', 'Look up typed address'}]
        self.assertEqual(len(seattle_actions), 2)
        self.assertTrue(all(node['when'] == '${settings.useSeattleAddress != false}' or 'settings.useSeattleAddress != false' in node.get('when', '') for node in seattle_actions))

    def test_paid_benefits_are_in_configured_settings_and_lead_with_done_sync(self):
        controls = self.address['items']
        first_row = controls[0]
        lead = next(node for node in first_row['items'] if node.get('text') == 'Sync Done status across all my devices')
        self.assertEqual(first_row['height'], '56dp')
        self.assertIn('Sync Done status across all my devices, locked', lead['accessibilityLabel'])
        self.assertIn('settings.premium', first_row['items'][0]['text'])
        self.assertEqual(next(node for node in first_row['items'] if node.get('text') == 'On automatically')['when'], '${settings.premium}')
        manage = next(node for node in controls if node.get('label') == 'Manage or cancel subscription')
        self.assertEqual(manage['when'], '${settings.subscriptionManageable}')
        self.assertEqual(manage['eventArguments'], ['settings:manage'])
        self.assertIn('pendingLabel', manage)
        buy, = [node for node in controls if node.get('label') == 'See subscription offer']
        self.assertEqual(buy['when'], '${!settings.selfHosted && !settings.premium && settings.purchaseAvailable}')
        self.assertEqual(buy['eventArguments'], ['settings:buy'])
        self.assertIn('pendingLabel', buy)
        self.assertNotIn('price', json.dumps(controls).lower())

    def test_code_redemption_is_feature_gated_near_subscription_settings_and_clears_after_submit(self):
        redemption = next(node for node in self.address['items'] if node.get('type') == 'Container' and node.get('when') == '${settings.giftCodesEnabled && !settings.alertOnly && !settings.setupStep && !settings.dataErased}')
        self.assertGreater(self.address['items'].index(redemption), 0)
        self.assertLess(self.address['items'].index(redemption), next(i for i, node in enumerate(self.address['items']) if node.get('field') == 'DraftAddress'))
        field = next(node for node in redemption['items'] if node.get('label') == 'Gift code')
        self.assertEqual(field['type'], 'Field')
        self.assertEqual(field['field'], 'DraftGiftCode')
        self.assertEqual(field['hint'], 'XXXX-XXXX')
        self.assertEqual(field['limit'], 9)
        action = next(node for node in redemption['items'] if node.get('type') == 'RedeemAction')
        self.assertEqual(action['eventArguments'], ['settings:redeem'])
        self.assertEqual(action['components'], ['giftCodeField'])
        self.assertEqual(action['clearDraft'], 'DraftGiftCode')
        submit = self.document['layouts']['RedeemAction']['item']['onPress'][-1]
        self.assertEqual(submit, {
            'type': 'SetValue', 'componentId': 'settingsForm',
            'property': '${clearDraft}', 'value': '',
        })
        self.assertIn('complimentaryUntil', json.dumps(redemption))
        self.assertIn('amazonSubscriber', json.dumps(redemption))

    def test_paid_features_stay_by_manual_reminders_and_chore_controls(self):
        manual_sync = next(node for node in self.address['items'] if node.get('type') == 'Container' and node.get('when') == "${(settings.addressConfigured || settings.pickupId) && settings.manual}")
        self.assertIn('Sync manual schedules across all my devices', json.dumps(manual_sync))
        manual_nudge = next(node for node in self.address['items'] if 'Premium syncs this manual schedule' in node.get('text', ''))
        self.assertIn('settings.manual', manual_nudge['when'])
        controls = next(node for node in self.address['items'] if node.get('type') == 'Container' and node.get('when') == '${settings.pickupId}')
        texts = [node for node in controls['items'] if node.get('type') == 'Text']
        self.assertTrue(any('custom reminder times' in node.get('text', '').lower() and 'settings.premium' in node.get('when', '') for node in texts))
        self.assertTrue(any('rotate chores' in node.get('text', '').lower() and 'settings.premium' in node.get('when', '') for node in texts))
        fields = [node for node in controls['items'] if node.get('type') == 'Field']
        self.assertEqual([node['when'] for node in fields], ['${(settings.premium || settings.selfHosted) && !environment.disallowEditText}'] * 3)
        self.assertTrue(any(node.get('when') == '${(settings.premium || settings.selfHosted) && !environment.disallowEditText}' and node.get('label') == 'Save reminder settings' for node in controls['items']))

    def test_settings_use_garbage_day_branding(self):
        title = next(node for node in self.header['items'] if node.get('type') == 'Text')
        self.assertEqual(title['text'], 'Garbage Day')

    def test_household_deletion_requires_confirmation_and_allows_cancel(self):
        open_delete = next(node for node in self.items if node.get('accessibilityLabel') == 'Delete all Garbage Day data')
        self.assertEqual(open_delete['onPress']['type'], 'SetValue')
        self.assertTrue(open_delete['onPress']['value'])
        confirm = next(node for node in self.items if node.get('display') == "${ConfirmErase ? 'normal' : 'none'}")
        _, erase, cancel = confirm['items']
        self.assertEqual(erase['eventArguments'], ['settings:erase-all'])
        self.assertEqual(confirm['when'], '${!settings.alertOnly && !settings.dataErased}')
        self.assertFalse(cancel['onPress']['value'])


if __name__ == '__main__':
    unittest.main()
