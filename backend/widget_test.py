"""Operator-controlled visual tests on one registered development device."""

from datetime import datetime, timedelta
import hashlib
import json
import re
from uuid import uuid4


CONTROL_KEY = "widget-test-control"
PICKUP_PREFIX = "widget-test-"


def pending(record, key, now):
    until = record.get(key)
    return bool(until and datetime.fromisoformat(until) > now)


def reset(record, **fields):
    return {"userId": record["userId"], "revision": record["revision"], **fields}


def target_hash(user_id, device_id):
    data = json.dumps([user_id, device_id], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def pair_device(app, user_id, device_id, now, *, source):
    if not app.widget_tests:
        return False
    lease = app.store.try_acquire_delivery(user_id)
    if not lease:
        return False
    try:
        user = app.store.get(user_id)
        if (not app._request_allowed(user, app.request_time) and app.request_user == user_id
                or user.get("disabled") or user.get("erased") or user.get("pendingLifecycle")
                or device_id not in user.get("devices", [])):
            return False

        def bind(record):
            if (record.get("pairSource") != source or not pending(record, "pairUntil", now)
                    or record.get("expectedTargetHash") != target_hash(user_id, device_id)):
                return record
            return reset(record, target={"userId": user_id, "deviceId": device_id}, targetBound=True)

        return app.change(CONTROL_KEY, bind)
    finally:
        app.store.release_delivery(user_id, lease)


def pair_from_settings(app, user_id, device_id, now):
    return pair_device(app, user_id, device_id, now, source="settings")


def unpair(app, user_id, device_id):
    target = {"userId": user_id, "deviceId": device_id}

    def clear(record):
        return reset(record) if record.get("target") == target else record

    app.change(CONTROL_KEY, clear)


def overlay(control, user_id, device_id, now):
    if control.get("targetBound") is not True or control.get("target") != {"userId": user_id, "deviceId": device_id}:
        return None
    test = control.get("test", {})
    if not pending(test, "expiresAt", now):
        return None
    return test["state"]


def dismiss(app, user_id, device_id, pickup_id, now):
    def clear(record):
        state = overlay(record, user_id, device_id, now)
        if not state or state["pickupId"] != pickup_id:
            return record
        return reset(record, target=record["target"], targetBound=True)

    return app.change(CONTROL_KEY, clear)


def valid_target_hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def command(app, verb, now, expected_target_hash=None):
    if not app.widget_tests:
        return {"status": "disabled"}

    if verb in {"pair", "pair-install"}:
        if not valid_target_hash(expected_target_hash):
            return {"status": "invalid"}
        source = "install" if verb == "pair-install" else "settings"

        def begin(record):
            if pending(record.get("test", {}), "expiresAt", now):
                return record
            return reset(record, pairUntil=(now + timedelta(minutes=5)).isoformat(), pairSource=source, expectedTargetHash=expected_target_hash)

        app.change(CONTROL_KEY, begin)

    elif verb == "fire":
        local = now.astimezone(app.timezone)
        test = {
            "expiresAt": (now + timedelta(minutes=30)).isoformat(),
            "state": {
                "status": "active",
                "pickupId": PICKUP_PREFIX + uuid4().hex,
                "pickupRelativeText": "Today",
                "pickupDateText": f"{local:%A, %B} {local.day}",
                "pickupMonthDayText": f"{local:%B} {local.day}",
                "addressConfigured": True,
                "recycling": True,
                "binStages": {"trash": "open", "recycling": "open"},
                "holidayText": "Test reminder",
            },
        }

        def arm(record):
            target = record.get("target")
            if not target or record.get("targetBound") is not True or pending(record.get("test", {}), "expiresAt", now):
                return record
            user = app.store.get(target["userId"])
            if (user.get("disabled") or user.get("erased") or user.get("pendingLifecycle")
                    or target["deviceId"] not in user.get("devices", [])):
                return reset(record)
            return record | {"test": test}

        app.change(CONTROL_KEY, arm)

    elif verb == "cancel":
        def clear(record):
            if not record.get("test") or record.get("targetBound") is not True or not record.get("target"):
                return record
            return reset(record, target=record["target"], targetBound=True)

        app.change(CONTROL_KEY, clear)

    control = app.store.get(CONTROL_KEY)
    if (pending(control, "pairUntil", now)
            and isinstance(control.get("expectedTargetHash"), str)
            and re.fullmatch(r"[0-9a-f]{64}", control["expectedTargetHash"])):
        return {"status": "pairing", "expiresAt": control["pairUntil"]}
    target = control.get("target")
    if not target or control.get("targetBound") is not True:
        return {"status": "unpaired"}
    user_id, device_id = target["userId"], target["deviceId"]
    current = app.store.get(user_id)
    if (current.get("disabled") or current.get("erased") or current.get("pendingLifecycle")
            or device_id not in current.get("devices", [])):
        return {"status": "unpaired"}
    if verb in {"fire", "cancel"}:
        app.publish(user_id, now, only_device=device_id)
        current = app.store.get(user_id)
        control = app.store.get(CONTROL_KEY)
        if control.get("target") != target:
            return command(app, "status", now)
    state = overlay(control, user_id, device_id, now)
    result = {"status": "active", "expiresAt": control["test"]["expiresAt"]} if state else {"status": "paired"}
    if state or verb == "cancel":
        result["deliveryConfirmed"] = app.delivery_confirmed(current, device_id, now, control)
    return result
