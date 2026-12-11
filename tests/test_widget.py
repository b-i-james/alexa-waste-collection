import json
import os
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from backend import handler

PACKAGE = Path("skill-package/dataStorePackages/waste-reminder")
USER_EVENT = {
    "context": {
        "System": {
            "application": {"applicationId": "test-skill"},
            "user": {"userId": "test-user"},
        }
    },
    "request": {
        "type": "Alexa.Presentation.APL.UserEvent",
        "arguments": ["waste-reminder:complete"],
    },
}


class WidgetTests(unittest.TestCase):
    def test_touch_updates_user_and_returns_no_speech(self):
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill"}),
            patch.object(handler, "complete") as complete,
        ):
            response = handler.lambda_handler(USER_EVENT, None)
        complete.assert_called_once_with("test-user")
        self.assertEqual(response, {"version": "1.0", "response": {"shouldEndSession": True}})

    def test_wrong_skill_is_rejected(self):
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "other-skill"}),
            patch.object(handler, "complete") as complete,
            self.assertRaises(PermissionError),
        ):
            handler.lambda_handler(USER_EVENT, None)
        complete.assert_not_called()

    def test_other_events_cannot_complete(self):
        event = deepcopy(USER_EVENT)
        event["request"]["arguments"] = ["unexpected"]
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill"}),
            patch.object(handler, "complete") as complete,
        ):
            handler.lambda_handler(event, None)
        complete.assert_not_called()

    def test_lifecycle_acknowledgement_omits_session_flag(self):
        event = deepcopy(USER_EVENT)
        event["request"] = {"type": "Alexa.DataStore.PackageManager.UsagesInstalled"}
        with patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill"}):
            self.assertEqual(handler.lambda_handler(event, None), {"version": "1.0", "response": {}})

    def test_completion_uses_datastore_with_user_fanout(self):
        with (
            patch.dict(os.environ, {"ALEXA_CLIENT_ID": "fixture", "ALEXA_CLIENT_SECRET": "fixture"}),
            patch.object(
                handler, "post_json", side_effect=[{"access_token": "fixture"}, {"results": [
                    {"type": "SUCCESS"}, {"type": "DEVICE_UNAVAILABLE"},
                ]}]
            ) as post,
            self.assertLogs("backend.handler", level="INFO") as logs,
        ):
            handler.complete("test-user")
        auth, update = [call.args[0] for call in post.call_args_list]
        self.assertIn(b"scope=alexa%3A%3Adatastore", auth.data)
        body = json.loads(update.data)
        self.assertEqual(body["target"], {"type": "USER", "id": "test-user"})
        self.assertEqual(body["commands"], [{
            "type": "PUT_OBJECT", "namespace": "WasteReminder", "key": "state",
            "content": {"status": "completed"},
        }])
        self.assertIn("1/2", logs.output[0])
        self.assertNotIn("test-user", logs.output[0])

    def test_configured_tap_carries_occurrence_and_device_to_service(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {"deviceId": "test-device"}
        event["request"]["arguments"].append("2026-12-10")
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
        ):
            result = handler.lambda_handler(event, None)
        self.assertEqual(service.return_value.complete_and_publish.call_args.args[:3], (
            "test-user", "test-device", "2026-12-10",
        ))
        self.assertEqual(service.return_value.complete_and_publish.call_args.args[3].tzinfo, handler.timezone.utc)
        self.assertEqual(result, {"version": "1.0", "response": {"shouldEndSession": True}})

    def test_only_persisted_current_tap_gets_widget_feedback(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {"deviceId": "test-device"}
        event["request"]["presentationUri"] = "widget://fixture"
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
        ):
            result = handler.lambda_handler(event, None)["response"]
            service.return_value.complete_and_publish.assert_not_called()
            self.assertEqual(result, {"shouldEndSession": True})
            event["request"]["arguments"].append("2026-12-10")
            service.return_value.complete_and_publish.return_value = False
            self.assertEqual(handler.lambda_handler(event, None)["response"], {"shouldEndSession": True})
            service.return_value.complete_and_publish.return_value = True
            result = handler.lambda_handler(event, None)["response"]

        directive, = result.pop("directives")
        self.assertEqual(result, {"shouldEndSession": True})
        self.assertEqual(directive["presentationUri"], "widget://fixture")
        command, show, pause, hide = directive["commands"]
        document = json.loads((PACKAGE / "documents/document.json").read_text())
        layout = document["mainTemplate"]["items"][0]
        self.assertEqual(command["componentId"], layout["id"])
        self.assertEqual(command["property"], layout["bind"][0]["name"])
        self.assertEqual(command["value"], "2026-12-10")
        self.assertEqual((show["property"], show["value"]), ("celebrating", True))
        self.assertEqual(pause, {"type": "Idle", "delay": 650})
        self.assertEqual((hide["property"], hide["value"]), ("celebrating", False))

    def test_pickup_routine_intent_returns_plain_text_without_opening_settings(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {"deviceId": "test-device"}
        event["request"] = {
            "type": "IntentRequest",
            "intent": {"name": "PickupRoutineIntent"},
        }
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
        ):
            service.return_value.pickup_routine.return_value = "Don't forget to take out the trash!"
            result = handler.lambda_handler(event, None)

        self.assertEqual(result, {"version": "1.0", "response": {
            "outputSpeech": {"type": "PlainText", "text": "Don't forget to take out the trash!"},
            "shouldEndSession": True,
        }})
        service.return_value.pickup_routine.assert_called_once()
        service.return_value.settings.assert_not_called()
        service.return_value.save_address.assert_not_called()
        service.return_value.save_preferences.assert_not_called()
        service.return_value.clear_settings.assert_not_called()

    def test_pickup_routine_intent_is_silent_outside_active_today_window(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {"deviceId": "test-device"}
        event["request"] = {"type": "IntentRequest", "intent": {"name": "PickupRoutineIntent"}}
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
        ):
            service.return_value.pickup_routine.return_value = None
            result = handler.lambda_handler(event, None)

        self.assertEqual(result, {"version": "1.0", "response": {"shouldEndSession": True}})
        service.return_value.settings.assert_not_called()

    def test_settings_done_publishes_through_service_completion_path(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {"deviceId": "test-device"}
        event["request"] = {
            "type": "Alexa.Presentation.APL.UserEvent",
            "token": handler.settings.TOKEN,
            "arguments": ["settings:done", "2026-12-10", True],
        }
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
        ):
            handler.lambda_handler(event, None)
        service.return_value.complete_and_publish.assert_called_once()
        args = service.return_value.complete_and_publish.call_args.args
        self.assertEqual(args[:3], ("test-user", "test-device", "2026-12-10"))
        self.assertEqual(args[3].tzinfo, handler.timezone.utc)
        service.return_value.mark_done.assert_not_called()

    def test_widget_settings_opens_launch_settings_without_speech_or_mutation(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {
            "deviceId": "test-device",
            "supportedInterfaces": {"Alexa.Presentation.APL": {}},
        }
        event["context"]["System"]["apiAccessToken"] = "fixture-token"
        event["request"]["arguments"] = [handler.SETTINGS_EVENT]
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
            patch.object(handler, "refresh_entitlement") as refresh,
            patch.object(handler.settings, "device_address") as device_address,
        ):
            result = handler.lambda_handler(event, None)

        refresh.assert_called_once()
        service.return_value.settings.assert_called_once()
        service.return_value.save_address.assert_not_called()
        service.return_value.save_preferences.assert_not_called()
        service.return_value.clear_settings.assert_not_called()
        device_address.assert_not_called()
        response = result["response"]
        self.assertNotIn("outputSpeech", response)
        directive, = response["directives"]
        self.assertEqual(directive["type"], "Alexa.Presentation.APL.RenderDocument")
        self.assertEqual(directive["token"], handler.settings.TOKEN)

    def test_widget_settings_requires_apl_and_exact_argument(self):
        event = deepcopy(USER_EVENT)
        event["context"]["System"]["device"] = {"deviceId": "test-device", "supportedInterfaces": {}}
        event["request"]["arguments"] = [handler.SETTINGS_EVENT]
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
            patch.object(handler, "refresh_entitlement") as refresh,
        ):
            result = handler.lambda_handler(event, None)
        refresh.assert_called_once()
        self.assertEqual(result, {"version": "1.0", "response": {"shouldEndSession": True}})
        service.return_value.settings.assert_not_called()

        event["context"]["System"]["device"]["supportedInterfaces"] = {"Alexa.Presentation.APL": {}}
        event["request"]["arguments"] = [handler.SETTINGS_EVENT, "unexpected"]
        with (
            patch.dict(os.environ, {"ALEXA_SKILL_ID": "test-skill", "WASTE_TABLE_NAME": "fixture"}),
            patch.object(handler, "service") as service,
        ):
            result = handler.lambda_handler(event, None)
        self.assertEqual(result, {"version": "1.0", "response": {"shouldEndSession": True}})
        service.return_value.settings.assert_not_called()

    def test_device_delivery_excludes_unregistered_and_failed_targets(self):
        with patch.object(handler, "datastore_update", return_value=[
            {"deviceId": "first", "type": "SUCCESS"},
            {"deviceId": "second", "type": "DEVICE_UNAVAILABLE"},
            {"deviceId": "unexpected", "type": "SUCCESS"},
        ]) as update:
            successful = handler.send_devices(["first", "second"], {"status": "active"})
        update.assert_called_once_with(
            {"type": "DEVICES", "items": ["first", "second"]}, {"status": "active"},
        )
        self.assertEqual(successful, {"first"})

    def test_widget_package_references_match_handler(self):
        skill = json.loads(Path("skill-package/skill.json").read_text())["manifest"]
        manifest = json.loads((PACKAGE / "manifest.json").read_text())["manifest"]
        presentation = json.loads((PACKAGE / manifest["presentationDefinitions"][0]["url"]).read_text())
        document = json.loads((PACKAGE / presentation["documentUrl"]).read_text())
        json.loads((PACKAGE / presentation["datasourceUrl"]).read_text())
        interfaces = {item["type"]: item for item in skill["apis"]["custom"]["interfaces"]}
        self.assertEqual(interfaces["ALEXA_DATASTORE_PACKAGEMANAGER"]["packages"], [{"id": manifest["id"]}])
        self.assertEqual(manifest["id"], PACKAGE.name)
        binding, = document["settings"]["DataStore"]["dataBindings"]
        self.assertEqual((binding["namespace"], binding["key"]), (handler.NAMESPACE, handler.KEY))
        layout = document["mainTemplate"]["items"][0]["item"]["items"]
        actions = next(item for item in layout if item.get("id") == "pickupActions")
        button = next(item for item in actions["items"] if item.get("accessibilityLabel") == "Mark done")
        taps = button["onPress"]
        self.assertTrue(all(tap["flags"]["interactionMode"] == "INLINE" for tap in taps))
        self.assertTrue(all(tap["arguments"][0] == handler.COMPLETE_EVENT for tap in taps))


if __name__ == "__main__":
    unittest.main()
