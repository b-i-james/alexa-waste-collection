import json
from pathlib import Path
import unittest


DOCUMENT = Path("skill-package/dataStorePackages/waste-reminder/documents/document.json")


class WidgetLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(DOCUMENT.read_text())
        cls.root = cls.document["mainTemplate"]["items"][0]
        cls.components = cls.root["item"]["items"]

    def test_layout_shows_compact_next_pickup_copy_for_idle_and_completed(self):
        text_nodes = [component for component in self.components if component["type"] == "Text"]
        next_pickup = next(node for node in text_nodes if node["text"] == "${reminder.nextPickupText}")

        self.assertEqual(next_pickup["fontSize"], "6vw")
        self.assertIn("reminder.status != 'active'", next_pickup["display"])
        self.assertIn("reminder.status == 'completed'", next(node for node in text_nodes if node["text"] == "Done")["display"])
        self.assertIn("reminder.status == 'expired'", next(node for node in text_nodes if node["text"] == "Reminder expired")["display"])
        self.assertIn("reminder.status == 'idle' && !reminder.nextPickupText", next(node for node in text_nodes if node["text"] == "No upcoming pickup")["display"])
        self.assertEqual(next(node for node in text_nodes if node["text"] == "No upcoming pickup")["text"], "No upcoming pickup")

    def test_active_alert_preserves_title_and_uses_high_contrast_colors(self):
        active_title = next(node for node in self.components if node["type"] == "Text" and "Take out the trash" in node["text"])

        self.assertEqual(active_title["fontSize"], "8vw")
        self.assertEqual(active_title["color"], "#FFFFFF")
        self.assertEqual(self.root["backgroundColor"], "${reminder.status == 'active' ? '#7A1F12' : '#233647'}")
        self.assertIn("reminder.recycling", active_title["text"])

    def test_holiday_notice_is_bound_for_every_status(self):
        holiday = next(node for node in self.components if node["type"] == "Text" and node.get("text") == "${reminder.holidayText}")

        self.assertIn("reminder.holidayText", holiday["display"])
        self.assertIn("reminder.status == 'active'", holiday["color"])
        self.assertEqual(holiday["maxLines"], 2)

    def test_completion_button_sends_legacy_event_and_optional_pickup_id(self):
        button = next(component for component in self.components if component["type"] == "TouchWrapper")
        with_id = next(command for command in button["onPress"] if command.get("when") == "${reminder.pickupId}")
        without_id = next(command for command in button["onPress"] if command.get("when") == "${!reminder.pickupId}")

        self.assertEqual(button["display"], "${reminder.status == 'active' ? 'normal' : 'none'}")
        self.assertGreaterEqual(int(button["height"].removesuffix("dp")), 48)
        self.assertEqual(with_id["arguments"][0], "waste-reminder:complete")
        self.assertEqual(with_id["arguments"][1], "${reminder.pickupId}")
        self.assertEqual(without_id["arguments"], ["waste-reminder:complete"])
        self.assertTrue(all(command["flags"]["interactionMode"] == "INLINE" for command in button["onPress"]))

    def test_widget_stays_static_and_supports_legacy_status_only_payloads(self):
        serialized = json.dumps(self.document)

        self.assertNotIn("Speak", serialized)
        self.assertNotIn("AutoPage", serialized)
        self.assertNotIn("Rotate", serialized)
        self.assertTrue(any(node.get("display") == "${reminder.status == 'active' ? 'normal' : 'none'}" for node in self.components))


if __name__ == "__main__":
    unittest.main()
