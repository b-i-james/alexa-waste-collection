"""Exercise deletion and delivery retry through the Alexa Lambda entry points."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend import handler
from backend.service import WasteService
from test_lifecycle import Store


class EchoCleanupIntegrationTests(unittest.TestCase):
    def test_erase_resets_only_the_target_household_and_retries_an_offline_show(self):
        store = Store()
        store.records["alice"].update({
            "devices": ["online-show", "offline-show"],
            "profile": {"manual": {"garbage": {"weekday": 3}}, "choreNames": ["Sample Person"]},
            "completedBy": {"online-show": "sample-week"},
            "delivered": {"online-show": "sample-receipt"},
        })
        active = {"status": "active", "choreName": "Sample Person", "pickupId": "sample-week"}
        setup = {"status": "setup", "addressConfigured": False}
        displays = dict.fromkeys(("online-show", "offline-show", "unrelated-show"), active)
        offline = {"offline-show"}
        widget = Path("skill-package/dataStorePackages/waste-reminder/documents/document.json")
        binding, = json.loads(widget.read_text())["settings"]["DataStore"]["dataBindings"]

        def post(request):
            if request.full_url == "https://api.amazon.com/auth/o2/token":
                return {"access_token": "synthetic-token"}
            self.assertEqual(request.full_url, "https://api.amazonalexa.com/v1/datastore/commands")
            envelope = json.loads(request.data)
            command, = envelope["commands"]
            self.assertEqual(command["type"], "PUT_OBJECT")
            self.assertEqual((command["namespace"], command["key"]), (binding["namespace"], binding["key"]))
            results = []
            for device in envelope["target"]["items"]:
                if device in offline:
                    results.append({"type": "ERROR", "deviceId": device})
                else:
                    displays[device] = command["content"]
                    results.append({"type": "SUCCESS", "deviceId": device})
            return {"results": results}

        app = WasteService(store, handler.send_devices, widget_tests=True)
        event = {
            "context": {"System": {
                "application": {"applicationId": "synthetic-skill"},
                "user": {"userId": "alice"},
                "device": {"deviceId": "online-show"},
            }},
            "request": {
                "type": handler.USER_EVENT,
                "token": handler.settings.TOKEN,
                "arguments": ["settings:erase-all"],
            },
        }
        environment = {"WASTE_TABLE_NAME": "synthetic", "ALEXA_SKILL_ID": "synthetic-skill",
                       "ALEXA_CLIENT_ID": "synthetic", "ALEXA_CLIENT_SECRET": "synthetic"}
        with (
            patch.dict("os.environ", environment, clear=True),
            patch.object(handler, "post_json", side_effect=post),
            patch.object(handler, "service", return_value=app),
        ):
            response = handler.lambda_handler(event, None)["response"]
            self.assertNotIn("outputSpeech", response)
            self.assertTrue(response["directives"][0]["datasources"]["settings"]["dataErased"])
            erased = store.get("alice")
            self.assertEqual(set(erased), {"userId", "revision", "erased", "lifecycleAt", "pendingEchoCleanup"})
            self.assertEqual(erased["pendingEchoCleanup"]["devices"], ["offline-show"])
            self.assertEqual(displays, {"online-show": setup, "offline-show": active, "unrelated-show": active})

            offline.clear()
            context = SimpleNamespace(get_remaining_time_in_millis=lambda: 45_000)
            handler.scheduler_handler({"action": handler.TICK_EVENT}, context)

        self.assertEqual(displays, {"online-show": setup, "offline-show": setup, "unrelated-show": active})
        self.assertNotIn("pendingEchoCleanup", store.get("alice"))
        self.assertNotIn("target", store.get("widget-test-control"))
