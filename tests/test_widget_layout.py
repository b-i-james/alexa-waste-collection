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
        self.assertIn("status != 'active'", next_pickup["display"])
        self.assertIn("status == 'completed'", next(node for node in text_nodes if node["text"] == "Done")["display"])
        self.assertIn("status == 'expired'", next(node for node in text_nodes if node["text"] == "Reminder expired")["display"])
        self.assertIn("status == 'idle' && !reminder.nextPickupText", next(node for node in text_nodes if node["text"] == "No upcoming pickup")["display"])
        self.assertEqual(next(node for node in text_nodes if node["text"] == "No upcoming pickup")["text"], "No upcoming pickup")

    def test_active_alert_preserves_title_and_uses_high_contrast_colors(self):
        active_title = next(node for node in self.components if node["type"] == "Text" and "Take out the trash" in node["text"])

        self.assertEqual(active_title["fontSize"], "9vw")
        self.assertEqual(active_title["color"], "#FFFFFF")
        self.assertEqual(self.root["backgroundColor"], "${status == 'active' ? '#7A1F12' : '#233647'}")
        self.assertIn("reminder.recycling", active_title["text"])

    def test_settings_is_a_visible_accessible_tap_with_expected_event(self):
        header = next(node for node in self.components if node.get("type") == "Container" and node.get("direction") == "row")
        settings = next(node for node in header["items"] if node.get("accessibilityLabel") == "Settings")
        command, = settings["onPress"]

        self.assertEqual(settings["type"], "TouchWrapper")
        self.assertEqual(settings["role"], "button")
        self.assertGreaterEqual(int(settings["height"].removesuffix("dp")), 44)
        self.assertEqual(settings["display"], "${status == 'active' ? 'none' : 'normal'}")
        self.assertEqual(command["type"], "SendEvent")
        self.assertEqual(command["arguments"], ["waste-reminder:settings"])
        self.assertEqual(command["flags"]["interactionMode"], "STANDARD")
        self.assertEqual(settings["item"]["item"]["text"], "Settings")

    def test_manifest_version_is_1_3_0(self):
        manifest = json.loads(Path("skill-package/dataStorePackages/waste-reminder/manifest.json").read_text())

        self.assertEqual(manifest["manifest"]["version"], "1.3.0")

    def test_holiday_notice_is_bound_for_every_status(self):
        holiday = next(node for node in self.components if node["type"] == "Text" and node.get("text") == "${reminder.holidayText}")

        self.assertIn("reminder.holidayText", holiday["display"])
        self.assertIn("status == 'active'", holiday["color"])
        self.assertEqual(holiday["maxLines"], 2)

    def test_completion_button_requires_pickup_id(self):
        button = next(component for component in self.components if component["type"] == "TouchWrapper")
        command, = button["onPress"]

        self.assertIn("status == 'active' && reminder.pickupId", button["display"])
        self.assertGreaterEqual(int(button["height"].removesuffix("dp")), 48)
        self.assertEqual(command["arguments"], ["waste-reminder:complete", "${reminder.pickupId}"])
        self.assertEqual(command["flags"]["interactionMode"], "INLINE")
        status = next(value for value in self.root["bind"] if value["name"] == "status")
        self.assertIn("completedPickupId == reminder.pickupId", status["value"])

    def test_widget_stays_static_and_preserves_active_headline(self):
        serialized = json.dumps(self.document)

        self.assertNotIn("Speak", serialized)
        self.assertNotIn("AutoPage", serialized)
        self.assertNotIn("Rotate", serialized)
        self.assertTrue(any(node.get("display") == "${status == 'active' ? 'normal' : 'none'}" for node in self.components))


if __name__ == "__main__":
    unittest.main()
