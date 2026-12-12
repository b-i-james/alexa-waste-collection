import unittest
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch

from backend.store import DynamoStore


class ServiceError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class FakeTable:
    def __init__(self):
        self.items = {}
        self.calls = []
        self.error = None

    def get_item(self, **kwargs):
        self.calls.append(kwargs)
        item = self.items.get(kwargs["Key"]["userId"])
        return {"Item": deepcopy(item)} if item is not None else {}

    def put_item(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        item = kwargs["Item"]
        current = self.items.get(item["userId"])
        expected = kwargs.get("ExpressionAttributeValues", {}).get(":revision")
        if (expected is None and current is not None) or (expected is not None and (current is None or current.get("revision") != expected)):
            raise ServiceError("ConditionalCheckFailedException")
        self.items[item["userId"]] = deepcopy(item)
        return {}

    def update_item(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        key = kwargs["Key"]["userId"]
        values = kwargs["ExpressionAttributeValues"]
        if ":cursor" in values:
            self.items[key] = {"userId": key, "cursor": deepcopy(values[":cursor"])}
            return
        if ":token" in values:
            current = self.items.get(key, {})
            if ":now" in values:
                if current.get("leaseUntil", 0) > values[":now"]:
                    raise ServiceError("ConditionalCheckFailedException")
                self.items[key] = {"leaseUntil": values[":lease"], "leaseToken": values[":token"]}
            else:
                if current.get("leaseToken") != values[":token"]:
                    raise ServiceError("ConditionalCheckFailedException")
                self.items[key] = {"leaseUntil": 0}
            return
        if self.items.get(key, {}).get("leaseUntil", 0) > values[":now"]:
            raise ServiceError("ConditionalCheckFailedException")
        self.items[key] = {"leaseUntil": values[":lease"]}

    def scan(self, **kwargs):
        self.calls.append(kwargs)
        rows = [
            {"userId": "a", "devices": ["show"]},
            {"userId": "inert"},
            {"userId": "b", "devices": ["show"]},
        ]
        start = kwargs.get("ExclusiveStartKey", {}).get("userId")
        offset = next((i + 1 for i, row in enumerate(rows) if row["userId"] == start), 0)
        result = rows[offset:offset + kwargs["Limit"]]
        page = {"Items": deepcopy(result), "ScannedCount": len(result)}
        if offset + len(result) < len(rows):
            page["LastEvaluatedKey"] = {"userId": result[-1]["userId"]}
        return page


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.table = FakeTable()
        self.store = DynamoStore(self.table)

    def test_empty_and_consistent_read(self):
        self.assertEqual(self.store.get("a"), {"userId": "a", "revision": 0})
        self.assertTrue(self.table.calls[-1]["ConsistentRead"])

    def test_create_update_and_stale_snapshot(self):
        empty = self.store.get("a")
        updated = {"userId": "a", "revision": 99, "date": "2026-12-10"}
        before = deepcopy((empty, updated))
        self.assertTrue(self.store.put(empty, updated))
        self.assertEqual((empty, updated), before)
        self.assertFalse(self.store.put(empty, updated))
        current = self.store.get("a")
        self.assertEqual(current["revision"], 1)
        self.assertTrue(self.store.put(current, {"userId": "a", "date": "2026-12-11"}))
        self.assertFalse(self.store.put(current, updated))
        self.assertEqual(self.store.get("a")["revision"], 2)

    def test_other_errors_propagate_and_ids_must_match(self):
        with self.assertRaises(ValueError):
            self.store.put({"userId": "a", "revision": 0}, {"userId": "b"})
        self.table.error = ServiceError("ThrottlingException")
        with self.assertRaises(ServiceError):
            self.store.put({"userId": "a", "revision": 0}, {"userId": "a"})

    def test_scan_cursor_uses_escaped_dynamodb_attribute(self):
        list(self.store.users("delivery", lambda: True))
        checkpoint = next(call for call in self.table.calls if ":cursor" in call.get("ExpressionAttributeValues", {}))
        self.assertEqual(checkpoint["UpdateExpression"], "SET #cursor = :cursor")
        self.assertEqual(checkpoint["ExpressionAttributeNames"], {"#cursor": "cursor"})

    def test_lease_blocks_overlapping_refreshes(self):
        self.assertTrue(self.store.acquire_tick(100))
        self.assertFalse(self.store.acquire_tick(154))
        self.assertTrue(self.store.acquire_tick(155))

    @patch("time.time")
    def test_delivery_lease_ownership_and_expiry(self, clock):
        clock.return_value = 100
        first = self.store.try_acquire_delivery("a")
        self.assertIsInstance(first, str)
        self.assertIsNone(self.store.try_acquire_delivery("a"))
        other = self.store.try_acquire_delivery("b")
        self.assertIsInstance(other, str)
        clock.return_value = 155
        second = self.store.try_acquire_delivery("a")
        self.assertNotEqual(first, second)
        self.store.release_delivery("a", first)
        self.assertIsNone(self.store.try_acquire_delivery("a"))
        self.store.release_delivery("a", second)
        self.assertIsInstance(self.store.try_acquire_delivery("a"), str)

    @patch("time.time", return_value=100)
    def test_delivery_lease_propagates_service_errors(self, _clock):
        self.table.error = ServiceError("ThrottlingException")
        with self.assertRaises(ServiceError):
            self.store.try_acquire_delivery("a")
        with self.assertRaises(ServiceError):
            self.store.release_delivery("a", "token")

    def test_cursor_is_saved_before_yield_and_resumes_after_interruption(self):
        users = self.store.users("delivery", lambda: True, page_size=3)
        self.assertEqual(next(users)["userId"], "a")
        self.assertEqual(self.table.items["widget-refresh-cursor#delivery"]["cursor"], {"userId": "a"})
        users.close()
        self.assertEqual([u["userId"] for u in self.store.users("delivery", lambda: True, page_size=3)], ["b"])
        self.assertEqual(self.table.items["widget-refresh-cursor#delivery"]["cursor"], {})
        self.assertEqual(next(self.store.users("provider", lambda: True))["userId"], "a")
        scans = [call for call in self.table.calls if "Limit" in call]
        self.assertTrue(all(call["ConsistentRead"] for call in scans))
        self.assertEqual(scans[0]["Limit"], 3)

    def test_budget_stop_does_not_checkpoint_unprocessed_record(self):
        budget = iter([True, True, False])
        self.assertEqual([u["userId"] for u in self.store.users("delivery", lambda: next(budget), page_size=3)], ["a"])
        self.assertEqual(self.table.items["widget-refresh-cursor#delivery"]["cursor"], {"userId": "a"})
        self.assertEqual([u["userId"] for u in self.store.users("delivery", lambda: True)], ["b"])

    def test_batch_scans_500_households_in_twenty_pages(self):
        rows = [{"userId": f"household-{i:03}", "devices": ["show"]} for i in range(500)]
        def scan(**kwargs):
            cursor = kwargs.get("ExclusiveStartKey", {}).get("userId")
            start = int(cursor[-3:]) + 1 if cursor else 0
            batch = rows[start:start + kwargs["Limit"]]
            page = {"Items": batch, "ScannedCount": len(batch)}
            if start + len(batch) < len(rows):
                page["LastEvaluatedKey"] = {"userId": batch[-1]["userId"]}
            return page
        with patch.object(self.table, "scan", side_effect=scan) as calls:
            self.assertEqual(len(list(self.store.users("delivery", lambda: True))), 500)
            self.assertEqual(calls.call_count, 20)

    def test_ineligible_rows_only_checkpoint_page_boundaries(self):
        rows = [{"userId": f"household-{i:03}", "devices": ["show"]} for i in range(500)]
        def scan(**kwargs):
            cursor = kwargs.get("ExclusiveStartKey", {}).get("userId")
            start = int(cursor[-3:]) + 1 if cursor else 0
            batch = rows[start:start + kwargs["Limit"]]
            result = {"Items": batch, "ScannedCount": len(batch)}
            if start + len(batch) < len(rows):
                result["LastEvaluatedKey"] = {"userId": batch[-1]["userId"]}
            return result
        with patch.object(self.table, "scan", side_effect=scan):
            self.assertEqual(list(self.store.users("delivery", lambda: True, lambda _: False)), [])
        checkpoints = [call for call in self.table.calls if call.get("UpdateExpression") == "SET #cursor = :cursor"]
        self.assertEqual(len(checkpoints), 20)

    def test_tick_leases_are_independent(self):
        self.assertTrue(self.store.acquire_tick(100, "delivery"))
        self.assertTrue(self.store.acquire_tick(100, "provider"))
        self.assertFalse(self.store.acquire_tick(101, "delivery"))
        self.assertFalse(self.store.acquire_tick(101, "provider"))


if __name__ == "__main__":
    unittest.main()
