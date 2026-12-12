"""Household configuration, completion and widget delivery."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
import json
import hashlib
import hmac
import re
import logging
from time import sleep
from zoneinfo import ZoneInfo
from uuid import uuid4

from backend import manual_schedule, reminders, rotation, seattle, setup_address, us_setup, widget_test
from backend.provider_privacy import ProviderConfigError

ZONE = ZoneInfo("America/Los_Angeles")
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)
# Changing a widget's storage key invalidates receipts for the previous key.
DELIVERY_RECEIPT_PREFIX = "WastePickup:"
COMPLETION_LOCK_ATTEMPTS = 6
COMPLETION_LOCK_RETRY_SECONDS = 0.125
CALENDAR_HISTORY_DAYS = 35
CALENDAR_FUTURE_DAYS = 366
MAX_CALENDAR_ROWS = CALENDAR_HISTORY_DAYS + CALENDAR_FUTURE_DAYS + 1
MAX_PROVIDER_PICKUPS = 1_000
ECHO_CLEANUP_TTL = timedelta(days=7)


class LifecycleBusy(RuntimeError):
    """An in-progress delivery holds the household lease."""


def inactive(record):
    return bool(record.get("erased") or record.get("disabled") or record.get("pendingLifecycle"))


def paid(record, now, self_hosted=False):
    return self_hosted or bool(
        any(record.get(field) and datetime.fromisoformat(record[field]) > now
            for field in ("paidUntil", "complimentaryUntil"))
    )


def collection_timezone(profile):
    return ZoneInfo(profile["timezone"]) if profile.get("timezone") else ZONE


def manual_device(record, device_id, now, self_hosted):
    schedules = record.get("manualByDevice", {})
    shared = record.get("sharedManualDevice")
    return shared if paid(record, now, self_hosted) and shared in schedules else device_id


def profile_for_device(record, device_id, now, self_hosted):
    profile = record.get("profile", {})
    manual = record.get("manualByDevice", {}).get(manual_device(record, device_id, now, self_hosted))
    if not manual:
        return profile
    zone = collection_timezone(manual)
    schedule = manual_schedule.get_collections(manual["rules"], now.astimezone(zone).date())
    kept = {key: profile[key] for key in ("alertTime", "daysBefore", "choreNames", "choreAnchor") if key in profile}
    return kept | {"manual": True, "timezone": zone.key} | calendar_fields(schedule, now, timezone=zone)


def next_pickup(profile, now):
    local = now.astimezone(collection_timezone(profile))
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
    profile = profile_for_device(record, device_id, now, self_hosted)
    pickup = next_pickup(profile, now)
    premium = paid(record, now, self_hosted)
    completion_key = "household" if premium else device_id
    completed = record.get("completedBy", {}).get(completion_key)
    state = reminders.format_widget_state(
        pickup, now=now, timezone=collection_timezone(profile), tier="paid" if premium else "free",
        custom_time=profile.get("alertTime", "09:00"),
        days_before=int(profile.get("daysBefore", 1)),
        completed_pickup_id=completed,
        previous_pickups=[reminders.Pickup(
            date.fromisoformat(row["date"]), recycling=bool(row.get("recycling", False)),
            garbage=bool(row.get("garbage", True)), food_yard=bool(row.get("foodYard", False)),
        ) for row in profile.get("pickups", [])],
        material_names=profile.get("materialNames"),
    )
    state["addressConfigured"] = bool(profile.get("premCode") or profile.get("providerConfig") or profile.get("manual"))
    if pickup and pickup.garbage and premium and profile.get("choreNames"):
        name = rotation.assignee(
            pickup.actual_date, date.fromisoformat(profile["choreAnchor"]),
            profile["choreNames"], holiday_shift_days=pickup.holiday_shift_days or 0,
        )
        if name:
            state["choreName"] = name
    return state


def calendar_fields(schedule, now, previous_rows=(), *, timezone=ZONE):
    local = now.astimezone(timezone)
    today = local.date()
    earliest_history = today - timedelta(days=CALENDAR_HISTORY_DAYS)
    latest_pickup = today + timedelta(days=CALENDAR_FUTURE_DAYS)
    if len(schedule.pickups) > MAX_PROVIDER_PICKUPS:
        raise ValueError("Collection calendar exceeds the supported number of pickups.")
    rows_by_date = {}
    for pickup in schedule.pickups:
        if not earliest_history <= pickup.date <= latest_pickup:
            continue
        row = {"date": pickup.date.isoformat(), "garbage": bool(pickup.garbage),
               "recycling": bool(pickup.recycling), "foodYard": bool(pickup.food_yard)}
        if pickup.holiday_shift_days:
            row["holidayShiftDays"] = pickup.holiday_shift_days
            if pickup.holiday_name:
                row["holidayName"] = pickup.holiday_name[:80]
        rows_by_date[row["date"]] = row
    upcoming_from = today + timedelta(days=int(local.time() >= time(9)))
    for old in previous_rows:
        old_date = date.fromisoformat(old["date"])
        if earliest_history <= old_date < upcoming_from:
            rows_by_date.setdefault(old_date.isoformat(), {
                "date": old_date.isoformat(), "garbage": bool(old.get("garbage", True)),
                "recycling": bool(old.get("recycling", False)),
                "foodYard": bool(old.get("foodYard", False)),
            })
    rows = sorted(rows_by_date.values(), key=lambda row: row["date"])
    if len(rows) > MAX_CALENDAR_ROWS:
        raise ValueError("Collection calendar exceeds the supported date horizon.")
    result = {
        "pickups": rows,
        "calendarCheckedAt": now.isoformat(),
    }
    if getattr(schedule, "prem_code", None):
        result["premCode"] = schedule.prem_code
    material_names = reminders.sanitize_material_names(
        getattr(schedule, "material_names", None)
    )
    if material_names:
        result["materialNames"] = material_names
    return result


class WasteService:
    timezone = ZONE

    def __init__(self, store, send_state, *, self_hosted=False, lookup=seattle.get_collections,
                 widget_tests=False, provider_cipher=None, gift_codes_enabled=False, gift_code_key=""):
        self.store = store
        self.send_state = send_state
        self.self_hosted = self_hosted
        self.lookup = lookup
        self.widget_tests = widget_tests
        self.provider_cipher = provider_cipher
        self._gift_code_key = bytes.fromhex(gift_code_key) if isinstance(gift_code_key, str) and re.fullmatch(r"[0-9a-fA-F]{64}", gift_code_key) else None
        self.gift_codes_enabled = bool(gift_codes_enabled and self._gift_code_key)
        self.request_user = None
        self.request_time = None
        self.request_settings_generation = None

    def change(self, user_id, transform, *, settings_generation=None):
        for _ in range(3):
            current = self.store.get(user_id)
            if inactive(current):
                return False
            if self.request_user == user_id and not self._request_allowed(current, self.request_time):
                return False
            if settings_generation is not None and current.get("settingsGeneration", 0) != settings_generation:
                raise ValueError("Settings were cleared. Please try again.")
            updated = transform(current)
            if updated == current:
                return False
            if self.store.put(current, updated):
                return True
        raise RuntimeError("The setting changed in another session. Try again.")

    @staticmethod
    def lifecycle_time(value):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.utcoffset() is None:
                raise ValueError
            return parsed
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Invalid Alexa lifecycle timestamp.") from None

    def erase_household(self, user_id, *, event_time=None):
        """Erase one Alexa identity while fencing stale requests and deliveries."""
        clear_display = event_time is None
        event_time = event_time or datetime.now(timezone.utc).isoformat()
        event_at = self.lifecycle_time(event_time)
        provider_lease = self.store.try_acquire_provider(user_id)
        if not provider_lease:
            raise LifecycleBusy("A provider update is in progress. Please retry deletion.")
        lease = self.store.try_acquire_delivery(user_id)
        if not lease:
            self.store.release_provider(user_id, provider_lease)
            raise LifecycleBusy("A widget update is in progress. Please retry deletion.")
        try:
            for _ in range(3):
                current = self.store.get(user_id)
                if self.request_user == user_id and not self._request_allowed(current, self.request_time):
                    raise RuntimeError("The household session has expired.")
                if self._newer_lifecycle_pending(current, event_at):
                    return
                if event_at and current.get("lifecycleAt"):
                    previous = self.lifecycle_time(current["lifecycleAt"])
                    if event_at < previous or (event_at == previous and not current.get("erased")):
                        return
                    if event_at == previous and current.get("erased"):
                        break
                erased = {"userId": user_id, "revision": current["revision"], "erased": True}
                if event_time or current.get("lifecycleAt"):
                    erased["lifecycleAt"] = event_time or current["lifecycleAt"]
                if clear_display and current.get("devices"):
                    erased["pendingEchoCleanup"] = {
                        "devices": list(dict.fromkeys(current["devices"])),
                        "expiresAt": (event_at + ECHO_CLEANUP_TTL).isoformat(),
                    }
                if self.store.put(current, erased):
                    break
            else:
                raise RuntimeError("The household changed during deletion. Please retry.")
            def unpair(record):
                if record.get("target", {}).get("userId") == user_id:
                    return widget_test.reset(record)
                return record
            self.change(widget_test.CONTROL_KEY, unpair)
            if clear_display:
                return self._drain_echo_cleanup_locked(user_id, datetime.now(timezone.utc))
            return False
        finally:
            self.store.release_delivery(user_id, lease)
            self.store.release_provider(user_id, provider_lease)

    def _drain_echo_cleanup_locked(self, user_id, now):
        current = self.store.get(user_id)
        pending = current.get("pendingEchoCleanup")
        if not current.get("erased") or not pending:
            return False
        devices = pending["devices"]
        if now >= self.lifecycle_time(pending["expiresAt"]):
            remaining = []
        else:
            remaining = []
            for start in range(0, len(devices), 20):
                batch = devices[start:start + 20]
                try:
                    successful = set(self.send_state(batch, {"status": "setup", "addressConfigured": False}))
                except (OSError, ValueError, KeyError):
                    LOGGER.warning("Could not clear the widget display after household deletion.")
                    successful = set()
                remaining.extend(device for device in batch if device not in successful)
        for _ in range(3):
            current = self.store.get(user_id)
            if not current.get("erased") or current.get("pendingEchoCleanup") != pending:
                return bool(current.get("pendingEchoCleanup"))
            updated = current.copy()
            if remaining:
                updated["pendingEchoCleanup"] = pending | {"devices": remaining}
            else:
                updated.pop("pendingEchoCleanup", None)
            if self.store.put(current, updated):
                return bool(remaining)
        raise RuntimeError("Could not save Echo cleanup progress.")

    def drain_echo_cleanup(self, user_id, now):
        lease = self.store.try_acquire_delivery(user_id)
        if not lease:
            return True
        try:
            return self._drain_echo_cleanup_locked(user_id, now)
        finally:
            self.store.release_delivery(user_id, lease)

    def skill_disabled(self, user_id, persistence_status, event_time):
        if persistence_status not in ("PERSISTED", "NOT_PERSISTED"):
            raise ValueError("Unknown Alexa user information persistence status.")
        self._apply_lifecycle(user_id, persistence_status, event_time)

    def skill_enabled(self, user_id, event_time):
        self._apply_lifecycle(user_id, "ENABLED", event_time)

    def _newer_lifecycle_pending(self, current, event_at):
        pending = current.get("pendingLifecycle")
        return bool(pending and self.lifecycle_time(pending["time"]) > event_at)

    def _apply_lifecycle(self, user_id, action, event_time):
        event_at = self.lifecycle_time(event_time)
        try:
            if action == "NOT_PERSISTED":
                self.erase_household(user_id, event_time=event_time)
            else:
                self._lifecycle_update(user_id, event_at, event_time, enabled=action == "ENABLED")
        except LifecycleBusy:
            # Fence the account immediately. The scheduled refresh retries
            # this saved event even if Alexa never sends it a second time.
            for _ in range(3):
                current = self.store.get(user_id)
                previous = current.get("lifecycleAt")
                if (previous and event_at <= self.lifecycle_time(previous)
                        or self._newer_lifecycle_pending(current, event_at)):
                    return
                pending = {"action": action, "time": event_time}
                if current.get("pendingLifecycle") == pending:
                    return
                if self.store.put(current, current | {"pendingLifecycle": pending}):
                    return
            raise RuntimeError("Could not save the Alexa lifecycle event.") from None

    def _lifecycle_update(self, user_id, event_at, event_time, *, enabled):
        provider_lease = self.store.try_acquire_provider(user_id)
        if not provider_lease:
            raise LifecycleBusy("A provider update is in progress. Please retry.")
        lease = self.store.try_acquire_delivery(user_id)
        if not lease:
            self.store.release_provider(user_id, provider_lease)
            raise LifecycleBusy("A widget update is in progress. Please retry.")
        try:
            for _ in range(3):
                current = self.store.get(user_id)
                if self._newer_lifecycle_pending(current, event_at):
                    return
                if current.get("lifecycleAt") and event_at <= self.lifecycle_time(current["lifecycleAt"]):
                    return
                updated = current | {"lifecycleAt": event_time}
                updated.pop("pendingLifecycle", None)
                if enabled:
                    updated.pop("disabled", None)
                    updated.pop("erased", None)
                    updated.pop("pendingEchoCleanup", None)
                elif not current.get("erased"):
                    updated["disabled"] = True
                if self.store.put(current, updated):
                    return
            raise RuntimeError("The household changed during lifecycle update. Please retry.")
        finally:
            self.store.release_delivery(user_id, lease)
            self.store.release_provider(user_id, provider_lease)

    def _request_allowed(self, current, request_time):
        if inactive(current):
            return False
        floor = current.get("lifecycleAt")
        if not floor:
            return True
        try:
            return self.lifecycle_time(request_time) > self.lifecycle_time(floor)
        except ValueError:
            return False

    def accepts_request(self, user_id, request_time):
        return self._request_allowed(self.store.get(user_id), request_time)

    def authorize_request(self, user_id, request_time):
        self.request_user, self.request_time = user_id, request_time
        current = self.store.get(user_id)
        self.request_settings_generation = current.get("settingsGeneration", 0)
        return self._request_allowed(current, request_time)

    def settings_generation(self, user_id):
        if self.request_user == user_id:
            return self.request_settings_generation
        return self.store.get(user_id).get("settingsGeneration", 0)

    def register(self, user_id, device_id, installed):
        def update(current):
            devices = set(current.get("devices", []))
            if installed:
                devices.add(device_id)
            else:
                devices.discard(device_id)
            result = current | {"devices": sorted(devices)}
            for field in ("delivered", "completedBy", "setupByDevice"):
                if not installed and device_id in current.get(field, {}):
                    result[field] = {key: value for key, value in current[field].items() if key != device_id}
            return result

        self.change(user_id, update)
        if not installed and self.widget_tests:
            widget_test.unpair(self, user_id, device_id)

    def set_entitlement(self, user_id, paid_until, *, purchasable=False):
        self.change(user_id, lambda record: record | {"paidUntil": paid_until, "purchaseAvailable": purchasable})

    def redeem_code(self, user_id, code, now):
        if not self.gift_codes_enabled:
            raise ValueError("Gift code redemption is unavailable.")
        if not isinstance(user_id, str) or not user_id or user_id.startswith("gift-code#"):
            raise ValueError("Invalid household.")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9A-HJKMNP-TV-Za-hjkmnp-tv-z\s-]{8,16}", code, flags=re.ASCII):
            raise ValueError("Invalid gift code.")
        canonical = re.sub(r"[\s-]", "", code).upper()
        if not re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{8}", canonical):
            raise ValueError("Invalid gift code.")
        key = "gift-code#" + hmac.new(self._gift_code_key, canonical.encode("ascii"), hashlib.sha256).hexdigest()
        until = (now.astimezone(timezone.utc) + timedelta(days=365)).isoformat()
        def store_call(method, *args):
            try:
                return method(*args)
            except Exception:
                LOGGER.warning("Gift code redemption could not reach storage.")
                raise RuntimeError("Could not redeem the code. Please try again.") from None

        if self.request_user == user_id:
            generation = self.request_settings_generation
        else:
            generation = store_call(self.store.get, user_id).get("settingsGeneration", 0)
        attempt_recorded = False
        for _ in range(6):
            current = store_call(self.store.get, user_id)
            if inactive(current) or (self.request_user == user_id and not self._request_allowed(current, self.request_time)):
                raise ValueError("The household session has expired.")
            if current.get("settingsGeneration", 0) != generation:
                raise ValueError("Settings were cleared. Please try again.")
            if paid(current, now):
                raise ValueError("This household already has active Plus access.")
            if not attempt_recorded:
                attempts = current.get("giftCodeAttempts", {})
                expires = attempts.get("until")
                if not expires or now >= datetime.fromisoformat(expires):
                    attempts = {"count": 0, "until": (now.astimezone(timezone.utc) + timedelta(minutes=15)).isoformat()}
                if attempts["count"] >= 5:
                    raise ValueError("Too many code attempts. Please try again in 15 minutes.")
                updated = current | {"giftCodeAttempts": attempts | {"count": attempts["count"] + 1}}
                if not store_call(self.store.put, current, updated):
                    continue
                current = updated | {"revision": current["revision"] + 1}
                attempt_recorded = True
            if store_call(self.store.redeem_gift, current, key, until):
                return until
            if store_call(self.store.get, key).get("giftState") != "available":
                raise ValueError("This gift code is invalid or has already been used.")
        raise RuntimeError("The household changed in another session. Try again.")

    def mark_done(self, user_id, device_id, pickup_id, now):
        def update(current):
            if device_id not in current.get("devices", []):
                return current
            state = widget_state(current, device_id, now, self_hosted=self.self_hosted)
            if state.get("pickupId") != pickup_id or state["status"] != "active":
                return current
            completion = {device_id: pickup_id}
            if paid(current, now, self.self_hosted):
                completion["household"] = pickup_id
            return current | {"completedBy": current.get("completedBy", {}) | completion}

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
        generation = self.settings_generation(user_id)
        schedule = self.lookup(address=address.strip())
        self.save_schedule(user_id, schedule, now, settings_generation=generation)

    def provider_available(self, provider):
        if provider["module"] in {"seattle_gov", "manual"}:
            return True
        if not self.provider_cipher or len(us_setup.fields(provider)) > 12:
            return False
        from backend import us_sources

        return us_sources.supported(us_setup.source_key(provider))

    def edit_setup(self, user_id, device_id, *, step=None, choice=None, start=False, back=False, cancel=False,
                   skip_address=False):
        def update(record):
            drafts = record.get("setupByDevice", {})
            if cancel:
                return record | {"setupByDevice": {key: value for key, value in drafts.items() if key != device_id}}
            current = drafts.get(device_id, {})
            if start:
                draft = {}
            elif back:
                draft = us_setup.previous_step(current)
            elif skip_address:
                if us_setup.current_step(current) != "address":
                    raise ValueError("Start with your country before setting up a schedule.")
                draft = current | {"provider": us_setup.MANUAL_ID}
            else:
                draft = us_setup.select(current, step, choice, self.provider_available)
            return record | {"setupByDevice": drafts | {device_id: draft}}

        self.change(user_id, update, settings_generation=self.settings_generation(user_id))

    def accept_setup_address(self, user_id, device_id, address, now):
        generation = self.settings_generation(user_id)
        current = self.store.get(user_id).get("setupByDevice", {}).get(device_id, {})
        if us_setup.current_step(current) != "address":
            raise ValueError("This setup screen changed. Start again to change your collection address.")

        candidates = setup_address.local_providers(address, self.provider_available)
        draft = current | {"region": address["region"], "candidates": candidates}
        if len(candidates) == 1:
            provider = us_setup.provider_by_id(candidates[0])
            values = setup_address.provider_values(provider, address)
            if all(field["id"] in values for field in us_setup.fields(provider) if field["required"]):
                self.lookup_setup_provider(user_id, device_id, current, provider, values, now, generation)
                return True
            draft["provider"] = provider["id"]
            draft["providerInferred"] = True
        elif not candidates and not self.provider_available(us_setup.provider_by_id(us_setup.CALENDAR_LINK_ID)):
            draft["provider"] = us_setup.MANUAL_ID
            draft["providerInferred"] = True

        def update(record):
            drafts = record.get("setupByDevice", {})
            if drafts.get(device_id) != current:
                raise ValueError("This setup screen changed. Start again to change your collection address.")
            return record | {"setupByDevice": drafts | {device_id: draft}}

        self.change(user_id, update, settings_generation=generation)
        return False

    def save_setup(self, user_id, device_id, provider_id, components, now, *, alexa_address=None):
        generation = self.settings_generation(user_id)
        record = self.store.get(user_id)
        current = record.get("setupByDevice", {}).get(device_id, {})
        provider = us_setup.provider_by_id(provider_id)
        if provider is None or current.get("provider") != provider_id or not self.provider_available(provider):
            raise ValueError("This setup screen changed. Choose your provider again.")
        if provider_id == us_setup.MANUAL_ID:
            values = us_setup.read_inputs(provider, components)
            timezone = us_setup.timezone(provider, values)
            self.save_manual_setup(user_id, device_id, us_setup.manual_rules(values), timezone, now, settings_generation=generation)
            return
        if alexa_address is not None and provider["module"] != "seattle_gov":
            raise ValueError("Enter the fields required by this provider.")
        values = us_setup.read_inputs(provider, components) if alexa_address is None else {"address": alexa_address}
        self.lookup_setup_provider(user_id, device_id, current, provider, values, now, generation)

    def lookup_setup_provider(self, user_id, device_id, draft, provider, values, now, generation):
        config = {}
        if provider["module"] == "seattle_gov":
            schedule = self.lookup(address=values["address"])
        else:
            from backend import us_sources

            timezone = us_setup.timezone(provider, values)
            schedule = us_sources.get_collections(us_setup.source_key(provider), provider.get("defaults", {}) | values, timezone)
            config = {
                "providerId": provider["id"], "timezone": timezone,
                "providerConfig": self.provider_cipher.encrypt(user_id, provider["id"], values),
            }
        self.save_schedule(user_id, schedule, now, config=config, setup=(device_id, draft), settings_generation=generation)

    def save_manual_setup(self, user_id, device_id, values, timezone, now, *, settings_generation=None):
        local = now.astimezone(ZoneInfo(timezone)).date()
        rules = manual_schedule.normalize(values, local)
        if not any(pickup.date >= local for pickup in manual_schedule.get_collections(rules, local).pickups):
            raise ValueError("Enter at least one pickup starting within the next six months.")

        def update(current):
            drafts = current.get("setupByDevice", {})
            if drafts.get(device_id, {}).get("provider") != us_setup.MANUAL_ID:
                raise ValueError("This setup screen changed. Choose your provider again.")
            schedules = current.get("manualByDevice", {}) | {device_id: {"rules": rules, "timezone": timezone}}
            complete = current.get("completedBy", {})
            reset = {device_id, "household"} if paid(current, now, self.self_hosted) else {device_id}
            return current | {
                "manualByDevice": schedules, "sharedManualDevice": device_id,
                "setupByDevice": {key: value for key, value in drafts.items() if key != device_id},
                "completedBy": {key: value for key, value in complete.items() if key not in reset},
            }

        self.change(user_id, update, settings_generation=settings_generation)

    def save_schedule(self, user_id, schedule, now, *, config=None, setup=None, settings_generation=None):
        if not schedule.pickups:
            raise ValueError("No collection schedule was found.")
        config = config or {}

        def update(current):
            profile = current.get("profile", {})
            drafts = current.get("setupByDevice", {})
            if setup and drafts.get(setup[0]) != setup[1]:
                raise ValueError("This setup screen changed. Choose your provider again.")
            changed_address = bool(config or profile.get("providerConfig")) or (
                profile.get("premCode") != getattr(schedule, "prem_code", None)
            )
            merged_calendar = calendar_fields(
                schedule, now, () if changed_address else profile.get("pickups", []),
                timezone=collection_timezone(config),
            )
            if config:
                merged_calendar.pop("premCode", None)
            kept = {key: value for key, value in profile.items()
                    if key not in {"premCode", "materialNames", "providerId", "providerConfig", "timezone",
                                   "calendarAttemptAt", "calendarAttemptToken"}}
            reset = {"completedBy": {}, "delivered": {}} if changed_address else {}
            if setup:
                reset["setupByDevice"] = {key: value for key, value in drafts.items() if key != setup[0]}
                reset["manualByDevice"] = {key: value for key, value in current.get("manualByDevice", {}).items()
                                           if key != setup[0]}
                if paid(current, now, self.self_hosted) or current.get("sharedManualDevice") == setup[0]:
                    reset["sharedManualDevice"] = ""
            return current | {"profile": kept | config | merged_calendar} | reset

        self.change(user_id, update, settings_generation=settings_generation)

    def save_preferences(self, user_id, alert_time, days_before, roster, now):
        generation = self.settings_generation(user_id)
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
                start = now.astimezone(collection_timezone(profile)).date()
                if upcoming:
                    start = upcoming.actual_date - timedelta(days=upcoming.holiday_shift_days or 0)
                anchor = start.isoformat()
            return current | {"profile": profile | {
                "alertTime": alert_time, "daysBefore": int(days_before),
                "choreNames": names, "choreAnchor": anchor,
            }}

        self.change(user_id, update, settings_generation=generation)

    def clear_settings(self, user_id, device_id=None, now=None):
        def update(current):
            manual = current.get("manualByDevice", {})
            local_only = device_id is not None and now is not None and not paid(current, now, self.self_hosted)
            if local_only and device_id in manual:
                complete = current.get("completedBy", {})
                shared = current.get("sharedManualDevice")
                drafts = current.get("setupByDevice", {})
                return current | {
                    "settingsGeneration": current.get("settingsGeneration", 0) + 1,
                    "manualByDevice": {key: value for key, value in manual.items() if key != device_id},
                    "completedBy": {key: value for key, value in complete.items() if key != device_id},
                    "setupByDevice": {key: value for key, value in drafts.items() if key != device_id},
                    "sharedManualDevice": "" if shared == device_id else shared or "",
                }
            keep = ("userId", "revision", "devices", "paidUntil", "complimentaryUntil", "purchaseAvailable", "giftCodeAttempts")
            if local_only:
                keep += ("manualByDevice", "sharedManualDevice")
            return {key: current[key] for key in keep if key in current} | {
                "settingsGeneration": current.get("settingsGeneration", 0) + 1}

        self.change(user_id, update)

    def settings(self, user_id, device_id, now, notice=""):
        record = self.store.get(user_id)
        profile = profile_for_device(record, device_id, now, self.self_hosted)
        premium = paid(record, now, self.self_hosted)
        def active_expiry(field):
            value = record.get(field)
            if not isinstance(value, str):
                return None
            try:
                expiry = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            return value if expiry.tzinfo is not None and expiry > now else None

        paid_until = active_expiry("paidUntil")
        complimentary_until = active_expiry("complimentaryUntil")
        fields = {
            "premium": premium, "notice": notice,
            "amazonSubscriber": bool(paid_until and not self.self_hosted),
            "complimentaryUntil": complimentary_until,
            "manual": bool(profile.get("manual")),
            "selfHosted": self.self_hosted,
            "purchaseAvailable": bool(record.get("purchaseAvailable") and not premium),
            "alertTime": profile.get("alertTime", "09:00"),
            "daysBefore": str(profile.get("daysBefore", 1)),
            "roster": ", ".join(profile.get("choreNames", [])) if premium else "",
            "useSeattleAddress": not (profile.get("providerId") or profile.get("manual")),
        }
        state = widget_state(record, device_id, now, self_hosted=self.self_hosted)
        drafts = record.get("setupByDevice", {})
        if not state["addressConfigured"] or device_id in drafts:
            fields.update(us_setup.view(drafts.get(device_id, {}), self.provider_available))
        return fields | state

    def pickup_routine(self, user_id, device_id, now):
        """Return pickup-day routine speech only during today's active window."""
        record = self.store.get(user_id)
        state = widget_state(record, device_id, now, self_hosted=self.self_hosted)
        profile = profile_for_device(record, device_id, now, self.self_hosted)
        today = now.astimezone(collection_timezone(profile)).date().isoformat()
        if (state.get("status") != "active" or state.get("pickupId") != today
                or not state.get("garbage", True)):
            return None
        waste = "trash and recycling" if state["recycling"] else "trash"
        return f"Don't forget to take out the {waste}!"

    def tick(self, now, phase="delivery", remaining_time_ms=None):
        if phase not in ("delivery", "provider"):
            raise ValueError("Unexpected scheduler phase")
        if not self.store.acquire_tick(int(now.timestamp()), phase):
            return
        # Provider calls can include four five-second requests; leave time for
        # those calls and the final DynamoDB write before the Lambda deadline.
        reserve_ms = 25000 if phase == "provider" else 10000
        can_continue = lambda: remaining_time_ms is None or remaining_time_ms() > reserve_ms
        control = self.store.get(widget_test.CONTROL_KEY) if phase == "delivery" and self.widget_tests else {}

        def eligible(current):
            try:
                if phase == "provider":
                    return self._provider_due(current, now)
                if current.get("pendingLifecycle") or current.get("pendingEchoCleanup"):
                    return True
                return (not inactive(current) and any(
                    not self.delivery_confirmed(current, device, now, control)
                    for device in current.get("devices", [])
                ))
            except Exception:
                LOGGER.warning("Could not evaluate scheduled household eligibility.")
                return False

        for current in self.store.users(phase, can_continue, eligible):
            try:
                if phase == "delivery":
                    self._refresh_household(current, now)
                else:
                    self._refresh_provider(current, now)
            except Exception:
                LOGGER.warning("Could not finish a scheduled household refresh.")

    def _refresh_household(self, current, now):
        pending = current.get("pendingLifecycle")
        if pending:
            self._apply_lifecycle(current["userId"], pending["action"], pending["time"])
            return
        if current.get("pendingEchoCleanup"):
            self.drain_echo_cleanup(current["userId"], now)
        if not inactive(current) and current.get("devices"):
            self.publish(current["userId"], now)

    def _provider_due(self, current, now):
        profile = current.get("profile", {})
        if inactive(current) or not current.get("devices") or not (profile.get("premCode") or profile.get("providerConfig")):
            return False
        if now - datetime.fromisoformat(profile["calendarCheckedAt"]) < timedelta(hours=6):
            return False
        attempted = profile.get("calendarAttemptAt")
        return not attempted or now - datetime.fromisoformat(attempted) >= timedelta(hours=1)

    def _refresh_provider(self, current, now):
        user_id = current["userId"]
        provider_lease = self.store.try_acquire_provider(user_id)
        if not provider_lease:
            return
        try:
            self._refresh_provider_locked(current, now)
        finally:
            self.store.release_provider(user_id, provider_lease)

    def _refresh_provider_locked(self, current, now):
        user_id = current["userId"]
        identity_fields = ("premCode", "providerId", "providerConfig", "timezone")
        identity = tuple(current.get("profile", {}).get(key) for key in identity_fields)
        lifecycle = current.get("lifecycleAt")
        lease = self.store.try_acquire_delivery(user_id)
        if not lease:
            return
        try:
            current = self.store.get(user_id)
            profile = current.get("profile", {})
            if (not self._provider_due(current, now) or current.get("lifecycleAt") != lifecycle
                    or tuple(profile.get(key) for key in identity_fields) != identity):
                return
            token = uuid4().hex
            updated = current | {"profile": profile | {"calendarAttemptAt": now.isoformat(), "calendarAttemptToken": token}}
            if not self.store.put(current, updated):
                return
        finally:
            self.store.release_delivery(user_id, lease)
        try:
            refreshed = self.refresh_calendar(user_id, profile, now)
        except (ProviderConfigError, ValueError, RuntimeError):
            LOGGER.warning("Collection provider refresh failed.")
            return
        lease = self.store.try_acquire_delivery(user_id)
        if not lease:
            return
        try:
            for _ in range(3):
                latest = self.store.get(user_id)
                latest_profile = latest.get("profile", {})
                if (inactive(latest) or not latest.get("devices") or latest.get("lifecycleAt") != lifecycle
                        or tuple(latest_profile.get(key) for key in identity_fields) != identity
                        or latest_profile.get("calendarAttemptToken") != token):
                    return
                updated = latest | {"profile": latest_profile | {"materialNames": {}} | refreshed}
                if self.store.put(latest, updated):
                    return
        finally:
            self.store.release_delivery(user_id, lease)

    def refresh_calendar(self, user_id, profile, now):
        if profile.get("providerConfig"):
            from backend import us_sources

            provider_id = profile["providerId"]
            provider = us_setup.catalog().get(provider_id)
            if not provider or not self.provider_available(provider):
                raise ValueError("Collection provider is unavailable.")
            values = self.provider_cipher.decrypt(user_id, provider_id, profile["providerConfig"])
            schedule = us_sources.get_collections(us_setup.source_key(provider), provider.get("defaults", {}) | values,
                                                  profile["timezone"])
        else:
            schedule = self.lookup(prem_code=profile["premCode"])
        if not schedule.pickups:
            raise ValueError("Empty collection schedule.")
        result = calendar_fields(schedule, now, profile.get("pickups", []), timezone=collection_timezone(profile))
        if profile.get("providerConfig"):
            result.pop("premCode", None)
        return result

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
            if self.request_user == user_id and not self._request_allowed(current, self.request_time):
                return
            devices = [] if inactive(current) else current.get("devices", [])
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
                if inactive(self.store.get(current["userId"])):
                    return
                try:
                    successful = self.send_state(devices[start:start + 20], json.loads(payload))
                except (OSError, ValueError, KeyError):
                    LOGGER.warning("Alexa widget delivery failed.")
                    continue
                delivered.update(dict.fromkeys(successful, DELIVERY_RECEIPT_PREFIX + payload))
        if delivered != current.get("delivered", {}):
            self.store.put(current, current | {"delivered": delivered})
