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

    def redeem_gift(self, snapshot: dict, code_key: str, until: str) -> bool:
        revision = snapshot["revision"]
        names = {"#id": "userId"}
        household = {"TableName": self.table.name,
                     "Item": snapshot | {"complimentaryUntil": until, "revision": revision + 1},
                     "ExpressionAttributeNames": names}
        if revision:
            household["ConditionExpression"] = "attribute_exists(#id) AND #revision = :revision"
            names["#revision"] = "revision"
            household["ExpressionAttributeValues"] = {":revision": revision}
        else:
            household["ConditionExpression"] = "attribute_not_exists(#id)"
        try:
            self.table.meta.client.transact_write_items(TransactItems=[
                {"Put": household},
                {"Update": {"TableName": self.table.name, "Key": {"userId": code_key},
                            "UpdateExpression": "SET giftState = :used",
                            "ConditionExpression": "giftState = :available",
                            "ExpressionAttributeValues": {":used": "used", ":available": "available"}}},
            ])
        except Exception as error:
            response = getattr(error, "response", {})
            reasons = response.get("CancellationReasons", [])
            if (response.get("Error", {}).get("Code") == "TransactionCanceledException"
                    and reasons and all(reason.get("Code") in ("None", "ConditionalCheckFailed") for reason in reasons)
                    and any(reason.get("Code") == "ConditionalCheckFailed" for reason in reasons)):
                return False
            raise
        return True

    def acquire_tick(self, now: int, phase="delivery") -> bool:
        # A refresh has a 45-second timeout. The lease keeps two asynchronous
        # deliveries from writing older states after a newer one.
        try:
            self.table.update_item(
                Key={"userId": "widget-refresh-lease" if phase == "delivery" else "widget-calendar-lease"},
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
        return self._try_acquire_household_lease("delivery", user_id)

    def try_acquire_provider(self, user_id: str) -> str | None:
        return self._try_acquire_household_lease("provider", user_id)

    def _try_acquire_household_lease(self, kind: str, user_id: str) -> str | None:
        now = time.time()
        token = str(uuid.uuid4())
        try:
            self.table.update_item(
                Key={"userId": f"{kind}-lease#{user_id}"},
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
        self._release_household_lease("delivery", user_id, token)

    def release_provider(self, user_id: str, token: str) -> None:
        self._release_household_lease("provider", user_id, token)

    def _release_household_lease(self, kind: str, user_id: str, token: str) -> None:
        try:
            self.table.update_item(
                Key={"userId": f"{kind}-lease#{user_id}"},
                UpdateExpression="SET leaseUntil = :released REMOVE leaseToken",
                ConditionExpression="leaseToken = :token",
                ExpressionAttributeValues={":released": 0, ":token": token},
            )
        except Exception as error:
            if getattr(error, "response", {}).get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def users(self, phase, can_continue, eligible=lambda item: bool(item.get("devices") or item.get("pendingLifecycle") or item.get("pendingEchoCleanup")), limit=500, page_size=25):
        """Resume scans after the last record checkpointed before processing."""
        cursor_id = f"widget-refresh-cursor#{phase}"
        cursor = self.table.get_item(Key={"userId": cursor_id}, ConsistentRead=True).get("Item", {}).get("cursor")

        def checkpoint(key):
            self.table.update_item(
                Key={"userId": cursor_id}, UpdateExpression="SET #cursor = :cursor",
                ExpressionAttributeNames={"#cursor": "cursor"},
                ExpressionAttributeValues={":cursor": key or {}},
            )

        scanned = 0
        while scanned < limit and can_continue():
            args = {"ConsistentRead": True, "Limit": min(page_size, limit - scanned)}
            if cursor:
                args["ExclusiveStartKey"] = cursor
            page = self.table.scan(**args)
            items = page.get("Items", [])
            scanned += page.get("ScannedCount", len(items))
            for item in items:
                if not can_continue():
                    return
                if not eligible(item):
                    continue
                cursor = {"userId": item["userId"]}
                checkpoint(cursor)
                yield item
            cursor = page.get("LastEvaluatedKey")
            checkpoint(cursor)
            if not cursor:
                return
