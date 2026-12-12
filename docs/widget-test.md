# Test the original widget prototype on an Echo Show

Use the original [version 1.0.0 widget package](https://github.com/b-i-james/alexa-waste-collection/tree/04a9f07) on a separate development skill with `WASTE_TABLE_NAME` unset for these manual tests. For the registered-device and scheduled pickup version, see [pickup settings and device acceptance](next-pickup.md). Its operator pairing requires an independently verified user and device identity in a private file; the window cannot bind an arbitrary first device.

## Create a development skill

```sh
scripts/import-widget.sh
ask smapi get-import-status --import-id "$(cat .local/smapi-import-id)"
```

Wait for `SUCCEEDED` and use `skill.skillId` from the result. For updates before setting an endpoint, run `scripts/import-widget.sh "$ALEXA_SKILL_ID"` against that test skill. After wiring the Lambda endpoint, retain the endpoint in any imported manifest or edit only the widget in the Alexa Developer Console.

Open the development skill in the [Alexa Developer Console](https://developer.amazon.com/alexa/console/ask). Build the en-US interaction model and enable testing at the **Development** stage. For a layout-only check, open **Build → Multimodal Responses → Widget → waste-reminder**. Select **Install**, select a compatible Echo Show registered to the developer's Amazon account, and choose **Send to Device**. The authoring tool's preview alone cannot test the device data store. [Amazon widget testing guide](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/test-widget.html)

## Exercise the reminder

After installation, select **Install → Update Datastore**, paste this array into **Data**, and choose **Send to Datastore**.

```json
[
  {
    "type": "PUT_OBJECT",
    "namespace": "WasteReminder",
    "key": "state",
    "content": {"status": "active", "recycling": true}
  }
]
```

- Verify both active messages by repeating the update with `recycling` set to `true` and `false`.
- From the home screen and from the widget panel, record what the device shows before and after the update. Record whether the reminder appears without a tap or only after opening its shortcut. Listen for any chime or speech at normal volume.
- To exercise completion, first [connect the test Lambda](aws.md). Install the widget on two devices registered to the same Alexa user and push active state to both. Tap **Mark done** on one. Check both devices show **Done**, and record propagation time and any sound. Repeat with another Amazon Household profile to establish the account boundary. The log entry reports the number of successful Data Store deliveries without device or user identifiers.
- To exercise expiration, push a `PUT_OBJECT` with `"content": {"status": "expired"}`. The tile should show **No active reminder** and hide **Mark done**.
- For the production gate, repeat these checks with the supported model and firmware matrix in [feasibility](feasibility.md). Record model, firmware, Alexa or Alexa+ mode, whether the widget is installable, default home-screen visibility, tap behavior, and update delay. Use the preview for layout and physical devices for delivery and sound.

The proof of concept uses a single synthetic reminder with manual state changes. Perform the checks in sequence. Automatic scheduling, durable completion, offline reconciliation, and synchronization across different Alexa accounts require backend work after the device gate.
