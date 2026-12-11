import json
from pathlib import Path
import unittest


DOCUMENT = Path("skill-package/dataStorePackages/waste-reminder/documents/document.json")


class WidgetLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(DOCUMENT.read_text())
        cls.root = cls.document["mainTemplate"]["items"][0]
        cls.header, cls.divider, cls.body = cls.root["item"]["items"]
        cls.components = cls.body["items"]
        cls.text_nodes = [component for component in cls.components if component["type"] == "Text"]

    def test_idle_layout_emphasizes_scope_and_formatted_date(self):
        heading = next(node for node in self.text_nodes if "Next trash and recycling pickup" in node["text"])
        date = next(node for node in self.text_nodes if node["text"] == "${reminder.pickupDateText || reminder.nextPickupText}")

        self.assertEqual(heading["fontSize"], "6vw")
        self.assertEqual(heading["maxLines"], 2)
        self.assertEqual(date["fontSize"], "${reminder.pickupDateText ? '12vw' : '8vw'}")
        self.assertEqual(date["maxLines"], "${reminder.pickupDateText ? 2 : 4}")
        self.assertIn("reminder.recycling", heading["text"])
        self.assertIn("reminder.pickupDateText", heading["display"])
        self.assertIn("reminder.nextPickupText", date["display"])
        self.assertEqual(self.divider["height"], "1dp")
        self.assertEqual(self.root["item"]["justifyContent"], "start")
        self.assertEqual(self.body["grow"], 1)
        self.assertLessEqual(int(date["spacing"].removesuffix("dp")), 4)
        self.assertEqual(self.root["backgroundColor"], "${status == 'active' ? '#7A1F12' : '#24332F'}")

    def test_empty_state_distinguishes_missing_address_and_legacy_payload(self):
        no_pickup = next(node for node in self.text_nodes if node["text"] == "No upcoming pickup")
        set_address = next(node for node in self.components if node.get("accessibilityLabel") == "Set collection address")

        self.assertIn("!(reminder.addressConfigured == false)", no_pickup["display"])
        self.assertIn("addressConfigured == false", set_address["display"])
        self.assertGreaterEqual(int(no_pickup["fontSize"].removesuffix("vw")), 8)
        command, = set_address["onPress"]
        self.assertEqual(command["arguments"], ["waste-reminder:settings"])
        self.assertGreaterEqual(int(set_address["height"].removesuffix("dp")), 48)

    def test_cog_remains_an_accessible_settings_control(self):
        settings = next(node for node in self.header["items"] if node.get("accessibilityLabel") == "Settings")
        command, = settings["onPress"]

        self.assertEqual(settings["role"], "button")
        self.assertGreaterEqual(int(settings["width"].removesuffix("dp")), 44)
        self.assertGreaterEqual(int(settings["height"].removesuffix("dp")), 44)
        self.assertEqual(settings["display"], "${status == 'active' ? 'none' : 'normal'}")
        self.assertEqual(command["arguments"], ["waste-reminder:settings"])
        self.assertEqual(command["flags"]["interactionMode"], "STANDARD")
        icon = settings["item"]["item"]["item"]
        self.assertEqual(icon["type"], "VectorGraphic")
        self.assertEqual(self.document["graphics"][icon["source"]]["type"], "AVG")

    def test_manifest_version_is_1_4_2(self):
        manifest = json.loads(Path("skill-package/dataStorePackages/waste-reminder/manifest.json").read_text())

        self.assertEqual(manifest["manifest"]["version"], "1.4.2")
        metadata = manifest["publishingInformation"]["locales"]["en-US"][0]["metadata"]
        self.assertEqual(metadata["name"], "Garbage Day")
        self.assertIn("Garbage Day", metadata["description"])

    def test_widget_uses_garbage_day_branding(self):
        self.assertEqual(self.header["items"][0]["text"], "Garbage Day")
        settings = next(node for node in self.header["items"] if node.get("accessibilityLabel") == "Settings")
        self.assertEqual(settings["accessibilityHint"], "Open Garbage Day settings")

    def test_holiday_explanation_remains_visible_for_any_status(self):
        holiday = next(node for node in self.text_nodes if node.get("text") == "${reminder.holidayText}")

        self.assertIn("reminder.holidayText", holiday["display"])
        self.assertIn("status == 'active'", holiday["color"])
        self.assertEqual(holiday["fontSize"], "${status == 'active' ? '4.5vw' : '6vw'}")
        self.assertEqual(holiday["maxLines"], "${status == 'active' ? 2 : 3}")

    def test_active_alert_and_inline_completion_fast_path_are_preserved(self):
        active_title = next(node for node in self.text_nodes if "Take out the trash" in node["text"])
        button = next(component for component in self.components if component["type"] == "TouchWrapper" and component.get("accessibilityLabel") == "Mark done")
        command, = button["onPress"]
        status = next(value for value in self.root["bind"] if value["name"] == "status")

        self.assertEqual(active_title["fontSize"], "${reminder.holidayText || reminder.choreName ? '10vw' : '12vw'}")
        self.assertEqual(active_title["maxLines"], 3)
        self.assertEqual(active_title["color"], "#FFFFFF")
        self.assertIn("reminder.recycling", active_title["text"])
        self.assertIn("status == 'active' && reminder.pickupId", button["display"])
        self.assertGreaterEqual(int(button["height"].removesuffix("dp")), 48)
        self.assertEqual(command["arguments"], ["waste-reminder:complete", "${reminder.pickupId}"])
        self.assertEqual(command["flags"]["interactionMode"], "INLINE")
        self.assertIn("completedPickupId == reminder.pickupId", status["value"])
        self.assertIn("status == 'completed'", next(node for node in self.text_nodes if node["text"] == "Done")["display"])
        self.assertIn("status == 'expired'", next(node for node in self.text_nodes if node["text"] == "Reminder expired")["display"])

    def test_widget_stays_static(self):
        serialized = json.dumps(self.document)

        self.assertNotIn("Speak", serialized)
        self.assertNotIn("AutoPage", serialized)
        self.assertNotIn("Rotate", serialized)


if __name__ == "__main__":
    unittest.main()
