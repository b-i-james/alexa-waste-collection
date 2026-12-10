# Pickup reminders and settings

The idle widget shows the next scheduled trash date and includes recycling when it falls on the same date. It also shows the reason and number of days early or late when Seattle's calendar and the regular route date support a holiday shift. The note stays visible from when that pickup becomes the next one until its reminder expires. The actual collection date drives all alert times.

| Feature | Free hosted | Paid hosted | Self-hosted |
| --- | --- | --- | --- |
| Seattle pickup dates and holiday note | Yes | Yes | Yes |
| Typed address or optional Alexa device address | Yes | Yes | Yes |
| Alert | 9 a.m. one day before | Local time one, two, or three days before | Same controls as paid hosted |
| Completed state | Only the tapped device | Installed devices under the same Alexa account | Same controls as paid hosted |
| Ordered weekly chore rotation | — | Yes | Yes |

The active window ends at 9 a.m. local time on pickup day. The hosted free settings replace the prototype's initial 8 a.m. default. The free self-hosted edition retains the configurable features. The widget shows who has trash duty when a rotation is configured. Enter names in order, separated by commas. Updating the order or names starts the new order with the next pickup. Holidays move the date without shifting the rotation week.

## Prominence on Echo Show

Use the built-in Favorite Widget Panel and Adaptive Content on a compatible Show. These device controls are available with the free widget. The idle tile becomes a high-contrast pickup alert with a **Mark done** button.

1. On the Echo Show, say “Go to Settings” and open **Display & Appearance**. Under **Home Screen Layout**, choose **Auto Full View** if offered. **Manual View** turns off proximity switching. If your device has an **Adaptive Content** switch, turn it **On** for proximity. Keep the camera enabled and the shutter open for this mode. [Adaptive Content settings](https://digprjsurvey.amazon.com/csad/help/node/Tu43EIpglI9JevFjDn)
2. Long-press the installed **Waste Collection** tile, select **Rearrange Widgets**, and drag the tile to the most visible position. You can also swipe up in portrait or left in landscape to find **Rearrange Widgets** in the panel. If the tile is missing and listed in the **Widget Gallery**, use **+** to add it. On models with Widget Shortcuts, tap the shortcut to open its widget. [Rearrange widgets](https://digprjsurvey.amazon.com/csad/help/node/G5WXK3LJF6UV4TBC) · [Drag or remove widgets](https://digprjsurvey.amazon.com/csad/help/node/G8532YE3HM6Q37SW) · [Add widgets](https://digprjsurvey.amazon.com/csad/help/node/G43W5FSE9NHDWUQV) · [Widget Shortcuts](https://digprjsurvey.amazon.com/csad/help/node/T3KG1JOHTXClybyhIa)
3. Return to Home and check the tile from nearby and across the room. Adaptive Content can show favorites up close and return to rotating Home content as you move away or after a period of time. For a widget-first default on devices with the Adaptive Content switch, turn it **Off** and select **Widget View** where offered. [How Adaptive Content works](https://digprjsurvey.amazon.com/csad/help/node/TBmEUlW1U7xwcgPvdl) · [Adaptive Content settings](https://digprjsurvey.amazon.com/csad/help/node/Tu43EIpglI9JevFjDn)

Set the layout and move the tile on each Show. The skill can refresh the installed widget remotely through Alexa's Data Store API. Alexa controls when the panel is visible. [Widget placement](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/about-widgets-and-apl.html) · [Data Store API](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/data-store-rest-api-reference.html)

- **Full-screen alert.** While a pickup is active and unacknowledged, `ShowReminderIntent` can display a full-screen reminder in a skill session with no speech directive. Try “Alexa, ask waste collection to show the trash reminder.” At other times it ends silently. This is a skill session and cannot redraw the Alexa home screen on a schedule. [APL interface](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/apl-interface.html)
- **Shortcut indicator.** Amazon's design guide describes a changed-state shortcut badge. Verify on a target model whether a third-party Data Store update can activate it before relying on it. [Widget shortcut statefulness](https://developer.amazon.com/en-US/alexa/alexa-haus/widget-guidelines#widget-shortcuts)

See the [silent visibility comparison](visibility.md) for other Alexa display surfaces and their limits.

## Set up the pickup-enabled development version

1. Build with `python3 scripts/package.py` and deploy the Lambda package. Use [AWS setup](aws.md) to connect the development skill. Import the new APL package with the existing endpoint retained, then rebuild the model. Reinstall the development widget on each device so the backend can register supported targets.
2. Have an AWS administrator grant the Lambda execution role `dynamodb:GetItem`, `dynamodb:PutItem`, `dynamodb:UpdateItem`, and `dynamodb:Scan` on `<stack-name>-profiles` only. Have the administrator create a Scheduler role with `lambda:InvokeFunction` on the widget Lambda only and trust `scheduler.amazonaws.com` for this account and the `<stack-name>-refresh` schedule group ARN. Deploy [the widget-state template](../infra/widget-state.yaml) in the Lambda account and region with the function ARN, that Scheduler role ARN, and `EnableRefresh=false`. The stack creates only the named table, group, and schedule. Set the function timeout to 45 seconds for cold starts, lookups, and device delivery. Preserve the existing Alexa variables, then add `WASTE_TABLE_NAME` from the stack output. Set `WASTE_SELF_HOSTED=true` only for a self-hosted instance.
3. In the skill, open **Waste Collection**, then type the Seattle street address or choose **Use Alexa device address** after granting optional Device Address permission in the Alexa app. The address is used to resolve the schedule. The backend stores the premises ID and dates for refresh. The street address is omitted from the widget data and app logs. Use **Clear saved settings** to remove the premises ID, calendar, reminder preferences, and chore names. The next scheduler tick clears the display on registered devices.
4. Enable the schedule in the stack. It refreshes active users on a one-minute tick, reloads the Seattle calendar about every six hours, and retries device updates without a success receipt. The Scheduler is intended for a small initial deployment. The collector scans one table and must be load-tested before opening it to a larger audience.
5. For the paid hosted tier, set `WASTE_PRODUCT_ID` to the approved subscription associated with this skill. The server checks the Amazon entitlement and current subscription period. To exercise a test product in a development skill only, set `WASTE_ALLOW_TEST_ISP=true`. Commerce enrollment, purchase/cancel certification, and the paid listing require separate setup. Entitlement currently refreshes during Alexa interactions. A subscriber who never opens or interacts with the skill can fall back to free at the stored period end. Verify background renewal and cancellation handling before enabling billing. [Amazon entitlements API](https://developer.amazon.com/en-US/docs/alexa/custom-skills/monetize-api-reference.html)

### Device acceptance

- A console test install can add a second tile alongside the original prototype. Keep the tile that shows **No upcoming pickup** or the next dated pickup. Long-press the original **No active reminder** tile or its shortcut and choose **Remove Widget** or **Remove**. On a device still running only the prototype, remove that tile before sending the development test install. [Remove or arrange widgets](https://digprjsurvey.amazon.com/csad/help/node/G8532YE3HM6Q37SW)
- Confirm idle text, an actual shifted-week sample, active styling, and completed text on the smallest Echo Show in use and at least one large device.
- In free mode, complete on one device and verify the second still shows the active tile. In paid or self-hosted mode, verify both show **Done** within a scheduler tick and that an event for an earlier pickup cannot complete a later pickup.
- Test manual input and optional address permission separately. Denying permission should leave typed address entry available on models that support the APL keyboard. No real address is in the fixtures.
- Save three sample names and check the next three pickup weeks, including one delayed pickup. Verify that the free tier does not display a chore name.
- Check the configured Home layout at both distances during the active alert and after **Mark done**. Record when Alexa hides the panel and whether a shortcut needs a tap.

The Seattle adapter uses the public SPU portal flow reused under MIT. Test against authorized SPU data before using it for a live address. Holiday descriptions require an unambiguous usual weekday and a matching calendar shift. [Seattle's published holiday collection schedule](https://atyourservice.seattle.gov/2026/11/19/2026-winter-holiday-waste-collection-schedule/)
