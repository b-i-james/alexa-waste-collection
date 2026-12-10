"""Durable user profiles with optimistic concurrency control."""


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

    def users(self):
        args = {"ConsistentRead": True}
        while True:
            page = self.table.scan(**args)
            yield from page.get("Items", [])
            key = page.get("LastEvaluatedKey")
            if not key:
                return
            args["ExclusiveStartKey"] = key
