"""Household configuration, completion and widget delivery."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
import json
import logging
from time import sleep
from zoneinfo import ZoneInfo

from backend import reminders, rotation, seattle, widget_test

ZONE = ZoneInfo("America/Los_Angeles")
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)
# Changing a widget's storage key invalidates receipts for the previous key.
DELIVERY_RECEIPT_PREFIX = "WastePickup:"
COMPLETION_LOCK_ATTEMPTS = 6
COMPLETION_LOCK_RETRY_SECONDS = 0.125


def paid(record, now, self_hosted=False):
    return self_hosted or bool(
        record.get("paidUntil") and datetime.fromisoformat(record["paidUntil"]) > now
    )


def next_pickup(profile, now):
    local = now.astimezone(ZONE)
    today = local.date()
    earliest = today + timedelta(days=int(local.time() >= time(9)))
    for row in sorted(profile.get("pickups", []), key=lambda item: item["date"]):
        pickup_date = date.fromisoformat(row["date"])
        if pickup_date >= earliest:
            return reminders.Pickup(
                pickup_date, recycling=bool(row.get("recycling", False)),
                holiday_shift_days=int(row.get("holidayShiftDays") or 0),
                holiday_name=row.get("holidayName"),
                garbage=bool(row.get("garbage", True)),
                food_yard=bool(row.get("foodYard", False)),
            )
    return None


def widget_state(record, device_id, now, *, self_hosted=False):
    profile = record.get("profile", {})
    pickup = next_pickup(profile, now)
    premium = paid(record, now, self_hosted)
    completion_key = "household" if premium else device_id
    completed = record.get("completedBy", {}).get(completion_key)
    state = reminders.format_widget_state(
        pickup, now=now, timezone=ZONE, tier="paid" if premium else "free",
        custom_time=profile.get("alertTime", "09:00"),
        days_before=int(profile.get("daysBefore", 1)),
        completed_pickup_id=completed,
        previous_pickups=[reminders.Pickup(
            date.fromisoformat(row["date"]), recycling=bool(row.get("recycling", False)),
            garbage=bool(row.get("garbage", True)), food_yard=bool(row.get("foodYard", False)),
        ) for row in profile.get("pickups", [])],
        material_names=profile.get("materialNames"),
    )
    state["addressConfigured"] = bool(profile.get("premCode"))
    if pickup and pickup.garbage and premium and profile.get("choreNames"):
        name = rotation.assignee(
            pickup.actual_date, date.fromisoformat(profile["choreAnchor"]),
            profile["choreNames"], holiday_shift_days=pickup.holiday_shift_days or 0,
        )
        if name:
            state["choreName"] = name
    return state


def calendar_fields(schedule, now, previous_rows=()):
    rows_by_date = {}
    for pickup in schedule.pickups:
        row = {"date": pickup.date.isoformat(), "garbage": bool(pickup.garbage),
               "recycling": bool(pickup.recycling), "foodYard": bool(pickup.food_yard)}
        if pickup.holiday_shift_days:
            row["holidayShiftDays"] = pickup.holiday_shift_days
            if pickup.holiday_name:
                row["holidayName"] = pickup.holiday_name
        rows_by_date[row["date"]] = row
    local = now.astimezone(ZONE)
    today = local.date()
    upcoming_from = today + timedelta(days=int(local.time() >= time(9)))
    earliest_history = today - timedelta(days=35)
    for old in previous_rows:
        old_date = date.fromisoformat(old["date"])
        if earliest_history <= old_date < upcoming_from:
            rows_by_date.setdefault(old_date.isoformat(), {
                "date": old_date.isoformat(), "garbage": bool(old.get("garbage", True)),
                "recycling": bool(old.get("recycling", False)),
                "foodYard": bool(old.get("foodYard", False)),
            })
    rows = sorted(rows_by_date.values(), key=lambda row: row["date"])
    result = {
        "premCode": schedule.prem_code,
        "pickups": rows,
        "calendarCheckedAt": now.isoformat(),
    }
    material_names = reminders.sanitize_material_names(
        getattr(schedule, "material_names", None)
    )
    if material_names:
        result["materialNames"] = material_names
    return result


class WasteService:
    timezone = ZONE

    def __init__(self, store, send_state, *, self_hosted=False, lookup=seattle.get_collections,
                 widget_tests=False):
        self.store = store
        self.send_state = send_state
        self.self_hosted = self_hosted
        self.lookup = lookup
        self.widget_tests = widget_tests

    def change(self, user_id, transform):
        for _ in range(3):
            current = self.store.get(user_id)
            updated = transform(current)
            if updated == current:
                return False
            if self.store.put(current, updated):
                return True
        raise RuntimeError("The setting changed in another session. Try again.")

    def register(self, user_id, device_id, installed):
        def update(current):
            devices = set(current.get("devices", []))
            if installed:
                devices.add(device_id)
            else:
                devices.discard(device_id)
            result = current | {"devices": sorted(devices)}
            for field in ("delivered", "completedBy"):
                if not installed and device_id in current.get(field, {}):
                    result[field] = {key: value for key, value in current[field].items() if key != device_id}
            return result

        self.change(user_id, update)
        if not installed and self.widget_tests:
            widget_test.unpair(self, user_id, device_id)

    def set_entitlement(self, user_id, paid_until):
        self.change(user_id, lambda record: record | {"paidUntil": paid_until})

    def mark_done(self, user_id, device_id, pickup_id, now):
        def update(current):
            if device_id not in current.get("devices", []):
                return current
            state = widget_state(current, device_id, now, self_hosted=self.self_hosted)
            if state.get("pickupId") != pickup_id or state["status"] != "active":
                return current
            key = "household" if paid(current, now, self.self_hosted) else device_id
            return current | {"completedBy": current.get("completedBy", {}) | {key: pickup_id}}

        return self.change(user_id, update)

    def complete_and_publish(self, user_id, device_id, pickup_id, now):
        if not isinstance(pickup_id, str):
            return False
        if pickup_id.startswith(widget_test.PICKUP_PREFIX):
            if not self.widget_tests or not widget_test.dismiss(self, user_id, device_id, pickup_id, now):
                return False
            try:
                self.publish(user_id, now, only_device=device_id)
            except Exception:
                LOGGER.warning("Could not restore the widget schedule immediately after test completion.")
            return True
        if self.mark_done(user_id, device_id, pickup_id, now):
            LOGGER.info("Saved widget completion.")
        else:
            current = self.store.get(user_id)
            state = widget_state(current, device_id, now, self_hosted=self.self_hosted)
            if (device_id not in current.get("devices", []) or state["status"] != "completed"
                    or state.get("pickupId") != pickup_id):
                return False

        try:
            self.publish(user_id, now, completion_device=device_id)
        except Exception:
            # The acknowledgement is durable. A failed push is retried by the scheduled refresh.
            LOGGER.warning("Could not publish widget completion immediately.")
        return True

    def save_address(self, user_id, address, now):
        if not isinstance(address, str) or not 5 <= len(address.strip()) <= 160:
            raise ValueError("Enter a Seattle street address.")
        schedule = self.lookup(address=address.strip())
        if not schedule.pickups:
            raise ValueError("No collection schedule was found.")
        def update(current):
            profile = current.get("profile", {})
            changed_address = profile.get("premCode") != schedule.prem_code
            merged_calendar = calendar_fields(schedule, now, () if changed_address else profile.get("pickups", []))
            reset = {"completedBy": {}, "delivered": {}} if changed_address else {}
            return current | {"profile": profile | {"materialNames": {}} | merged_calendar} | reset

        self.change(user_id, update)

    def save_preferences(self, user_id, alert_time, days_before, roster, now):
        valid_time = isinstance(alert_time, str) and len(alert_time) == 5
        if not valid_time or days_before not in ("1", "2", "3"):
            raise ValueError("Use a 24-hour time (HH:MM) and 1, 2, or 3 days.")
        try:
            parsed_time = time.fromisoformat(alert_time)
        except ValueError:
            raise ValueError("Use a 24-hour time such as 08:00.") from None
        if parsed_time.isoformat(timespec="minutes") != alert_time:
            raise ValueError("Use a 24-hour time such as 08:00.")
        names = list(rotation.parse_roster(roster))

        def update(current):
            if not paid(current, now, self.self_hosted):
                raise ValueError("Custom times and chore rotation require the paid plan.")
            profile = current.get("profile", {})
            anchor = profile.get("choreAnchor")
            if not anchor or names != profile.get("choreNames"):
                upcoming = next_pickup(profile, now)
                start = now.astimezone(ZONE).date()
                if upcoming:
                    start = upcoming.actual_date - timedelta(days=upcoming.holiday_shift_days or 0)
                anchor = start.isoformat()
            return current | {"profile": profile | {
                "alertTime": alert_time, "daysBefore": int(days_before),
                "choreNames": names, "choreAnchor": anchor,
            }}

        self.change(user_id, update)

    def clear_settings(self, user_id):
        def update(current):
            keep = ("userId", "revision", "devices", "paidUntil")
            return {key: current[key] for key in keep if key in current}

        self.change(user_id, update)

    def settings(self, user_id, device_id, now, notice=""):
        record = self.store.get(user_id)
        profile = record.get("profile", {})
        premium = paid(record, now, self.self_hosted)
        fields = {
            "premium": premium, "notice": notice,
            "alertTime": profile.get("alertTime", "09:00"),
            "daysBefore": str(profile.get("daysBefore", 1)),
            "roster": ", ".join(profile.get("choreNames", [])) if premium else "",
        }
        return fields | widget_state(record, device_id, now, self_hosted=self.self_hosted)

    def pickup_routine(self, user_id, device_id, now):
        """Return pickup-day routine speech only during today's active window."""
        record = self.store.get(user_id)
        state = widget_state(record, device_id, now, self_hosted=self.self_hosted)
        today = now.astimezone(ZONE).date().isoformat()
        if (state.get("status") != "active" or state.get("pickupId") != today
                or not state.get("garbage", True)):
            return None
        waste = "trash and recycling" if state["recycling"] else "trash"
        return f"Don't forget to take out the {waste}!"

    def tick(self, now):
        if not self.store.acquire_tick(int(now.timestamp())):
            return
        for current in self.store.users():
            profile = current.get("profile", {})
            if not current.get("devices"):
                continue
            if not profile.get("premCode"):
                self.publish(current["userId"], now)
                continue
            last_check = datetime.fromisoformat(profile["calendarCheckedAt"])
            if now - last_check >= timedelta(hours=6):
                try:
                    refreshed = calendar_fields(
                        self.lookup(prem_code=profile["premCode"]), now, profile.get("pickups", []),
                    )
                except seattle.SeattleProviderError:
                    LOGGER.warning("Seattle schedule refresh failed.")
                else:
                    updated = current | {"profile": profile | {"materialNames": {}} | refreshed}
                    if not self.store.put(current, updated):
                        continue
            self.publish(current["userId"], now)

    def publish(self, user_id, now, *, completion_device=None, only_device=None):
        lease = self.store.try_acquire_delivery(user_id)
        if completion_device or only_device:
            for _ in range(COMPLETION_LOCK_ATTEMPTS):
                if lease:
                    break
                sleep(COMPLETION_LOCK_RETRY_SECONDS)
                lease = self.store.try_acquire_delivery(user_id)
        if not lease:
            if completion_device:
                LOGGER.warning("Widget completion is waiting for another delivery to finish.")
            return

        try:
            # Both paths read after acquiring the lease so a scheduled send cannot overtake Done.
            current = self.store.get(user_id)
            devices = current.get("devices", [])
            if only_device:
                devices = [only_device] if only_device in devices else []
            elif completion_device in devices:
                if paid(current, now, self.self_hosted):
                    devices = [completion_device, *(device for device in devices if device != completion_device)]
                else:
                    devices = [completion_device]
            elif completion_device:
                return
            self.deliver(current, now, devices)
        finally:
            self.store.release_delivery(user_id, lease)

    def state_for_delivery(self, current, device_id, now, control):
        return widget_test.overlay(control, current["userId"], device_id, now) or widget_state(
            current, device_id, now, self_hosted=self.self_hosted,
        )

    def delivery_confirmed(self, current, device_id, now, control):
        state = self.state_for_delivery(current, device_id, now, control)
        return current.get("delivered", {}).get(device_id) == (
            DELIVERY_RECEIPT_PREFIX + json.dumps(state, sort_keys=True)
        )

    def deliver(self, current, now, devices):
        batches = defaultdict(list)
        delivered = current.get("delivered", {}).copy()
        control = self.store.get(widget_test.CONTROL_KEY) if self.widget_tests else {}
        for device_id in devices:
            state = self.state_for_delivery(current, device_id, now, control)
            serialized = json.dumps(state, sort_keys=True)
            if delivered.get(device_id) != DELIVERY_RECEIPT_PREFIX + serialized:
                batches[serialized].append(device_id)
        for payload, devices in batches.items():
            for start in range(0, len(devices), 20):
                try:
                    successful = self.send_state(devices[start:start + 20], json.loads(payload))
                except (OSError, ValueError, KeyError):
                    LOGGER.warning("Alexa widget delivery failed.")
                    continue
                delivered.update(dict.fromkeys(successful, DELIVERY_RECEIPT_PREFIX + payload))
        if delivered != current.get("delivered", {}):
            self.store.put(current, current | {"delivered": delivered})
