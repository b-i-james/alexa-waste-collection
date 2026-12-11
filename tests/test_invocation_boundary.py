"""Each Lambda entry point accepts only its intended event class."""
import os
import unittest
from unittest.mock import patch

from backend import handler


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
            service.return_value.tick.assert_called_once()

    def test_operator_accepts_only_exact_test_commands(self):
        with patch.dict(os.environ, {"WASTE_TABLE_NAME": "table", "WASTE_WIDGET_TEST_ENABLED": "true"}), patch.object(handler, "service") as service, patch.object(handler.widget_test, "command", return_value={"status": "active"}) as command:
            for event in ({"action": handler.TICK_EVENT}, {"action": "widget-test", "command": "fire", "extra": 1}, {}):
                self.assertEqual(handler.operator_handler(event, None), {"status": "invalid"})
            service.assert_not_called()
            self.assertEqual(handler.operator_handler({"action": "widget-test", "command": "fire"}, None), {"status": "active"})
            command.assert_called_once()

    def test_alexa_skill_id_remains_required(self):
        with patch.dict(os.environ, {"ALEXA_SKILL_ID": "expected"}), patch.object(handler, "service") as service:
            with self.assertRaises(PermissionError):
                handler.lambda_handler({"context": {"System": {"application": {"applicationId": "wrong"}}}}, None)
            service.assert_not_called()


if __name__ == "__main__":
    unittest.main()
