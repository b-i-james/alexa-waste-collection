"""Durable user profiles with optimistic concurrency control."""

import math
import time
import uuid


class DynamoStore:
    def __init__(self, table):
        self.table = table

    def get(self, user_id: str) -> dict:
        result = self.table.get_item(Key={"userId": user_id}, ConsistentRead=True)
        return result.get("Item", {"userId": user_id, "revision": 0})

    def put(self, snapshot: dict, updated: dict) -> bool:
        user_id = snapshot["userId"]
        if updated["userId"] != user_id:
            raise ValueError("User IDs must match")
        revision = snapshot["revision"]
        item = {**updated, "userId": user_id, "revision": revision + 1}
        args = {"Item": item, "ExpressionAttributeNames": {"#id": "userId"}}
        if revision == 0:
            args["ConditionExpression"] = "attribute_not_exists(#id)"
        else:
            args["ConditionExpression"] = "attribute_exists(#id) AND #revision = :revision"
            args["ExpressionAttributeNames"]["#revision"] = "revision"
            args["ExpressionAttributeValues"] = {":revision": revision}
        try:
            self.table.put_item(**args)
        except Exception as error:
            if getattr(error, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def acquire_tick(self, now: int) -> bool:
        # A refresh has a 45-second timeout. The lease keeps two asynchronous
        # deliveries from writing older states after a newer one.
        try:
            self.table.update_item(
                Key={"userId": "widget-refresh-lease"},
                UpdateExpression="SET leaseUntil = :lease",
                ConditionExpression="attribute_not_exists(leaseUntil) OR leaseUntil <= :now",
                ExpressionAttributeValues={":lease": now + 55, ":now": now},
            )
        except Exception as error:
            if getattr(error, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def try_acquire_delivery(self, user_id: str) -> str | None:
        now = time.time()
        token = str(uuid.uuid4())
        try:
            self.table.update_item(
                Key={"userId": f"delivery-lease#{user_id}"},
                UpdateExpression="SET leaseUntil = :lease, leaseToken = :token",
                ConditionExpression="attribute_not_exists(leaseUntil) OR leaseUntil <= :now",
                ExpressionAttributeValues={":lease": math.ceil(now) + 55, ":now": int(now), ":token": token},
            )
        except Exception as error:
            if getattr(error, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return None
            raise
        return token

    def release_delivery(self, user_id: str, token: str) -> None:
        try:
            self.table.update_item(
                Key={"userId": f"delivery-lease#{user_id}"},
                UpdateExpression="SET leaseUntil = :released REMOVE leaseToken",
                ConditionExpression="leaseToken = :token",
                ExpressionAttributeValues={":released": 0, ":token": token},
            )
        except Exception as error:
            if getattr(error, "response", {}).get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def users(self, phase, limit=10):
        """Advance the durable cursor before yielding each scanned record."""
        cursor_id = f"widget-refresh-cursor#{phase}"
        cursor = self.table.get_item(Key={"userId": cursor_id}, ConsistentRead=True).get("Item", {}).get("cursor")
        for _ in range(limit):
            args = {"ConsistentRead": True, "Limit": 1}
            if cursor:
                args["ExclusiveStartKey"] = cursor
            page = self.table.scan(**args)
            cursor = page.get("LastEvaluatedKey")
            self.table.update_item(
                Key={"userId": cursor_id}, UpdateExpression="SET cursor = :cursor",
                ExpressionAttributeValues={":cursor": cursor or {}},
            )
            for item in page.get("Items", []):
                yield item
            if not cursor:
                return
