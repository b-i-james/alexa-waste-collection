"""Each Lambda entry point accepts only its intended event class."""
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from backend import handler
from scripts.package import skill_manifest


class InvocationBoundaryTests(unittest.TestCase):
    def test_alexa_rejects_scheduler_and_operator_commands_before_service(self):
        with patch.object(handler, "service") as service:
            for event in ({"action": handler.TICK_EVENT}, {"action": "widget-test", "command": "fire"}):
                with self.subTest(event=event), self.assertRaises(PermissionError):
                    handler.lambda_handler(event, None)
            service.assert_not_called()

    def test_scheduler_accepts_only_exact_tick(self):
        with patch.dict(os.environ, {"WASTE_TABLE_NAME": "table"}), patch.object(handler, "service") as service:
            for event in ({"action": "widget-test", "command": "fire"}, {"action": handler.TICK_EVENT, "extra": 1}, {}):
                with self.subTest(event=event), self.assertRaises(PermissionError):
                    handler.scheduler_handler(event, None)
            service.assert_not_called()
            self.assertEqual(handler.scheduler_handler({"action": handler.TICK_EVENT}, None), {"status": "completed"})
            self.assertEqual(handler.scheduler_handler({"action": handler.CALENDAR_EVENT}, None), {"status": "completed"})
            self.assertEqual([call.args[1] for call in service.return_value.tick.call_args_list], ["delivery", "provider"])

    def test_scheduler_passes_remaining_time_callback(self):
        context = Mock()
        context.get_remaining_time_in_millis.return_value = 33000
        with patch.dict(os.environ, {"WASTE_TABLE_NAME": "table"}), patch.object(handler, "service") as app:
            handler.scheduler_handler({"action": handler.CALENDAR_EVENT}, context)
        args = app.return_value.tick.call_args.args
        self.assertEqual(args[1], "provider")
        self.assertEqual(args[2](), 33000)

    def test_operator_accepts_only_exact_test_commands(self):
        with patch.dict(os.environ, {"WASTE_TABLE_NAME": "table", "WASTE_WIDGET_TEST_ENABLED": "true"}), patch.object(handler, "service") as service, patch.object(handler.widget_test, "command", return_value={"status": "active"}) as command:
            widget_action = {"action": "widget-test"}
            target = "1" * 64
            for event in (
                {"action": handler.TICK_EVENT}, {},
                widget_action | {"command": "fire", "extra": 1},
                widget_action | {"command": "fire", "expectedTargetHash": target},
                widget_action | {"command": "pair"},
                widget_action | {"command": "pair-install", "expectedTargetHash": "invalid"},
            ):
                self.assertEqual(handler.operator_handler(event, None), {"status": "invalid"})
            service.assert_not_called()
            self.assertEqual(handler.operator_handler({"action": "widget-test", "command": "fire"}, None), {"status": "active"})
            command.assert_called_once()
            for verb in ("pair", "pair-install"):
                with self.subTest(verb=verb):
                    event = widget_action | {"command": verb, "expectedTargetHash": target}
                    self.assertEqual(handler.operator_handler(event, None), {"status": "active"})
                    self.assertEqual(command.call_args.args[1::2], (verb, target))

    def test_alexa_skill_id_remains_required(self):
        with patch.dict(os.environ, {"ALEXA_SKILL_ID": "expected"}), patch.object(handler, "service") as service:
            with self.assertRaises(PermissionError):
                handler.lambda_handler({"context": {"System": {"application": {"applicationId": "wrong"}}}}, None)
            service.assert_not_called()

    def test_alexa_disable_uses_the_account_from_the_envelope_without_a_device(self):
        timestamp = "2026-12-11T00:00:00Z"
        event = {
            "context": {"System": {"application": {"applicationId": "expected"}, "user": {"userId": "account"}}},
            "request": {"type": handler.SKILL_DISABLED, "eventCreationTime": timestamp,
                        "body": {"userInformationPersistenceStatus": "NOT_PERSISTED", "userId": "ignored"}},
        }
        with patch.dict(os.environ, {"ALEXA_SKILL_ID": "expected", "WASTE_TABLE_NAME": "test"}), patch.object(handler, "service") as service:
            handler.lambda_handler(event, None)
        service.return_value.skill_disabled.assert_called_once_with("account", "NOT_PERSISTED", timestamp)

    def test_settings_erasure_is_scoped_to_authorized_account(self):
        app = Mock()
        event = {"type": handler.USER_EVENT, "token": handler.settings.TOKEN, "arguments": ["settings:erase-all"]}
        for pending in (False, True):
            with self.subTest(pending=pending):
                app.reset_mock()
                app.erase_household.return_value = pending
                result = handler.settings_event(app, event, {}, "account", "show", None)
                app.erase_household.assert_called_once_with("account")
                data = result["response"]["directives"][0]["datasources"]["settings"]
                self.assertTrue(data["dataErased"])
                self.assertEqual("Display cleanup is pending." in data["notice"], pending)

    def test_skill_package_uses_alexa_endpoint_for_lifecycle_events(self):
        source = Path("skill-package/skill.json")
        prefix = "arn:aws:lambda:us-east-1:123456789012:function:"
        arn = prefix + "my-alexa-handler"
        manifest = skill_manifest(source, arn)["manifest"]
        self.assertEqual(manifest["events"]["endpoint"], {"uri": arn})
        self.assertEqual(manifest["apis"]["custom"]["endpoint"], {"uri": arn})
        self.assertEqual({row["eventName"] for row in manifest["events"]["subscriptions"]},
                         {"SKILL_ENABLED", "SKILL_DISABLED"})
        for name in ("alexa-waste-collection-widget-scheduler", "alexa-waste-collection-widget-operator"):
            with self.assertRaises(ValueError):
                skill_manifest(source, prefix + name)


if __name__ == "__main__":
    unittest.main()
