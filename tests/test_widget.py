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
        components = document["mainTemplate"]["items"][0]["item"]["items"]
        tap, = components[-1]["onPress"]
        self.assertEqual(tap["flags"]["interactionMode"], "INLINE")
        self.assertEqual(tap["arguments"], [handler.COMPLETE_EVENT])


if __name__ == "__main__":
    unittest.main()
