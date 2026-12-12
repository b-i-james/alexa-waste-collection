import json
from pathlib import Path
import unittest


PACKAGE = Path("skill-package/dataStorePackages/waste-reminder")


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(foreground, background):
    dark, light = sorted((luminance(foreground), luminance(background)))
    return (light + 0.05) / (dark + 0.05)


class WidgetLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads((PACKAGE / "documents/document.json").read_text())
        cls.root = cls.document["mainTemplate"]["items"][0]
        cls.header, cls.accent, cls.body, cls.footer = cls.root["item"]["items"][:4]
        cls.overlay = cls.root["item"]["items"][4]
        cls.text = {item["id"]: item for item in cls.body["items"]}
        cls.buttons = {item["id"]: item for item in cls.footer["items"]}

    def test_pickup_date_remains_available_in_relative_and_legacy_views(self):
        self.assertIn("reminder.pickupScopeText ||", self.text["pickupScope"]["text"])
        self.assertIn("Next trash and recycling pickup", self.text["pickupScope"]["text"])
        heading = self.text["pickupDay"]
        self.assertIn("pickupRelativeText || reminder.pickupWeekdayText", heading["text"])
        self.assertIn("pickupDateText || reminder.nextPickupText", heading["text"])
        detail = self.text["pickupCalendarDate"]
        self.assertIn("pickupRelativeText ? reminder.pickupDateText", detail["text"])
        self.assertIn("pickupMonthDayText", detail["text"])

    def test_setup_action_does_not_replace_the_no_pickup_state(self):
        setup = next(binding for binding in self.root["bind"] if binding["name"] == "setup")
        self.assertIn("reminder.addressConfigured == false", setup["value"])
        self.assertIn("!setup", self.text["emptyTitle"]["display"])
        self.assertEqual(self.text["setupDetail"]["text"], "Set up your collection schedule.")
        address = self.buttons["setAddress"]
        self.assertIn("&& setup", address["display"])
        self.assertEqual(address["onPress"][0]["commands"][1]["arguments"], ["waste-reminder:settings"])

    def test_gear_is_available_and_touch_targets_are_large(self):
        gear = next(item for item in self.header["items"] if item.get("accessibilityLabel", "").startswith("${settingsOpening"))
        self.assertNotIn("display", gear)
        self.assertEqual(gear["onPress"][0]["commands"][1]["flags"]["interactionMode"], "STANDARD")
        self.assertEqual(gear["onPress"][0]["commands"][1]["arguments"], ["waste-reminder:settings"])
        self.assertEqual(gear["accessibilityHint"], "Open Garbage Day settings")
        self.assertGreaterEqual(int(gear["width"].removesuffix("dp")), 48)
        for item in [gear, *self.buttons.values()]:
            self.assertEqual(item["role"], "button")
            self.assertGreaterEqual(int(item["height"].removesuffix("dp")), 48)

    def test_settings_taps_show_local_feedback_and_reset_on_independent_sequencer(self):
        gear = next(item for item in self.header["items"] if item.get("accessibilityLabel", "").startswith("${settingsOpening"))
        address = self.buttons["setAddress"]
        for control in (gear, address):
            self.assertEqual(control["disabled"], "${settingsOpening}")
            immediate, timeout = control["onPress"]
            self.assertEqual(immediate["type"], "Sequential")
            set_open, send_event = immediate["commands"]
            self.assertEqual(set_open["type"], "SetValue")
            self.assertEqual(set_open["componentId"], "wasteReminder")
            self.assertEqual(set_open["property"], "settingsOpening")
            self.assertTrue(set_open["when"].endswith("!settingsOpening}"))
            self.assertEqual(send_event["type"], "SendEvent")
            self.assertEqual(send_event["arguments"], ["waste-reminder:settings"])
            self.assertEqual(send_event["flags"]["interactionMode"], "STANDARD")
            self.assertEqual(timeout["sequencer"], "settingsFeedbackTimeout")
            self.assertEqual(timeout["commands"][0], {"type": "Idle", "delay": 5000})
            self.assertEqual(timeout["commands"][1]["value"], False)
        self.assertIn("Opening settings…", address["item"]["item"]["text"])
        indicator = gear["item"]["item"]["item"]["items"][1]
        self.assertEqual(indicator["text"], "…")
        self.assertEqual(indicator["display"], "${settingsOpening ? 'normal' : 'none'}")
        serialized = json.dumps(self.document)
        self.assertNotIn("EditText", serialized)
        for command in ("Speak", "PlayMedia"):
            self.assertNotIn(command, serialized)

    def test_manifest_and_widget_use_garbage_day_branding(self):
        manifest = json.loads((PACKAGE / "manifest.json").read_text())
        self.assertEqual(manifest["manifest"]["id"], "waste-reminder")
        self.assertEqual(manifest["manifest"]["version"], "1.8.0")
        metadata = manifest["publishingInformation"]["locales"]["en-US"][0]["metadata"]
        self.assertEqual(metadata["name"], "Garbage Day")
        brand = self.header["items"][0]
        self.assertEqual(brand["text"], '${active ? "It\'s Garbage Day!" : \'Garbage Day\'}')
        self.assertEqual(brand["fontSize"], "${compact ? '18dp' : '22dp'}")
        self.assertNotIn("fontFamily", brand)

    def test_acknowledgement_overlay_is_local_absolute_and_silent(self):
        self.assertEqual(self.overlay["position"], "absolute")
        self.assertEqual(self.overlay["display"], "${celebrationPickupId ? 'normal' : 'none'}")
        self.assertEqual(self.overlay["left"], 0)
        self.assertEqual(self.overlay["right"], 0)
        self.assertEqual(self.overlay["top"], 0)
        self.assertEqual(self.overlay["bottom"], 0)
        self.assertIn({"name": "celebrationPickupId", "value": ""}, self.root["bind"])
        self.assertEqual(self.overlay["item"]["item"]["item"]["items"][1]["text"], "✓")
        self.assertEqual(self.overlay["item"]["item"]["item"]["items"][1]["fontSize"], "42dp")
        encoded = json.dumps(self.document)
        for command in ("AutoPage", "Speak", "PlayMedia", "ControlMedia"):
            self.assertNotIn(command, encoded)
        self.assertNotIn("fontFamily", encoded)

    def test_holiday_message_is_rendered_with_or_without_an_active_alert(self):
        holiday = self.text["holidayMessage"]
        self.assertEqual(holiday["text"], "${reminder.holidayText}")
        self.assertIn("reminder.holidayText", holiday["display"])
        self.assertNotIn("active", holiday["display"])
        self.assertGreaterEqual(holiday["maxLines"], 3)

    def test_active_reminder_and_immediate_completion_contract(self):
        self.assertIn("reminder.pickupActionText ||", self.text["turnTitle"]["text"])
        self.assertIn("Take out the trash and recycling", self.text["turnTitle"]["text"])
        self.assertIn("reminder.pickupDoneText ||", self.text["completionDetail"]["text"])
        button = self.buttons["completePickup"]
        start, animation, command = button["onPress"]
        self.assertEqual(start, {
            "type": "SetValue", "componentId": "wasteReminder",
            "property": "celebrationPickupId", "value": "${reminder.pickupId}",
        })
        self.assertEqual(animation["sequencer"], "doneCelebration")
        self.assertEqual(animation["commands"][0]["type"], "AnimateItem")
        self.assertEqual(animation["commands"][0]["componentId"], "confetti")
        self.assertEqual(animation["commands"][1], {**start, "delay": 1100, "value": ""})
        self.assertEqual(button["disabled"], "${celebrationPickupId != ''}")
        self.assertIn("active && reminder.pickupId", button["display"])
        self.assertEqual(command["arguments"], ["waste-reminder:complete", "${reminder.pickupId}"])
        self.assertEqual(command["flags"]["interactionMode"], "INLINE")
        status = next(item for item in self.root["bind"] if item["name"] == "status")
        self.assertIn("completedPickupId == reminder.pickupId", status["value"])
        self.assertEqual(self.text["completionTitle"]["text"], "Done")
        for operation in ("Speak", "AutoPage"):
            self.assertNotIn(operation, json.dumps(self.document))

    def test_due_bin_stage_images_use_stage_sprite_and_only_render_for_present_keys(self):
        row = next(item for item in self.body["items"] if item.get("id") == "binStageIcons")
        images = {item["id"]: item for item in row["items"]}
        self.assertEqual(set(images), {"trashBinStage", "recyclingBinStage", "foodYardBinStage"})
        self.assertEqual(row["justifyContent"], "spaceAround")
        base = "https://raw.githubusercontent.com/b-i-james/alexa-waste-collection/d505e71c1e0449feb5c682724a36f60e5655436d/assets/bins/"
        for key, filename in (("trash", "trash"), ("recycling", "recycling"), ("foodYard", "foodYard")):
            image = images[f"{key}BinStage"]
            self.assertEqual(image["type"], "Image")
            self.assertEqual(
                image["source"],
                f"${{reminder.binStages.{key} ? '{base}{filename}-' + reminder.binStages.{key} + '.png' : ''}}",
            )
            self.assertEqual(image["display"], f"${{reminder.binStages && reminder.binStages.{key} ? 'normal' : 'none'}}")
            self.assertEqual(image["width"], "40dp")
            self.assertIn("compact ? '34dp' : '40dp'", image["height"])
        self.assertIn("compact ? '34dp' : '44dp'", row["height"])
        visible = next(binding for binding in self.root["bind"] if binding["name"] == "hasBinArt")
        self.assertIn("reminder.binStages.foodYard", visible["value"])
        self.assertIn("hasBinArt", row["display"])

    def test_primary_and_holiday_text_have_widget_contrast(self):
        for surface in ("#142620", "#90261B"):
            self.assertIn(surface, self.root["backgroundColor"])
            self.assertGreaterEqual(contrast(self.text["turnTitle"]["color"], surface), 4.5)
            self.assertGreaterEqual(contrast(self.text["holidayMessage"]["color"], surface), 4.5)
        for button in self.buttons.values():
            frame = button["item"]
            self.assertGreaterEqual(contrast(frame["item"]["color"], frame["backgroundColor"]), 4.5)


if __name__ == "__main__":
    unittest.main()
