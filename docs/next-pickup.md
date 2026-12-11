# Garbage Day pickup reminders and settings

The widget and skill are named **Garbage Day**. Alexa voice requests and custom Routine actions use the invocation name **Waste Collection**.

The idle widget shows the next scheduled Seattle collection date and the trash, recycling, or food and yard waste bins due that day. It also shows the reason and number of days early or late when Seattle's calendar and the regular route date support a holiday shift. The note stays visible from when that pickup becomes the next one until its reminder expires. The actual collection date drives all alert times.

| Feature | Free hosted | Paid hosted | Self-hosted |
| --- | --- | --- | --- |
| Seattle pickup dates and holiday note | Yes | Yes | Yes |
| Typed address or optional Alexa device address | Yes | Yes | Yes |
| Alert | 9 a.m. one day before | Local time one, two, or three days before | Same controls as paid hosted |
| Completed state | Only the tapped device | Installed devices under the same Alexa account | Same controls as paid hosted |
| Ordered weekly chore rotation | — | Yes | Yes |

The active window ends at 9 a.m. local time on pickup day. The hosted free settings replace the prototype's initial 8 a.m. default. The free self-hosted edition retains the configurable features. The widget shows who has trash duty when a rotation is configured. Enter names in order, separated by commas. Updating the order or names starts the new order with the next pickup. Holidays move the date without shifting the rotation week.

The widget leads with the collection day or **Today** and **Tomorrow** when the pickup is close. The date and holiday reason remain visible during the lead-up. During an active reminder the card turns red, puts the pickup action in large text, and keeps **Mark done** at the bottom. Done has its own text state. The settings cog stays in the same place. Settings offers the Echo's saved address or a typed Seattle address and explains the Seattle Public Utilities lookup before you submit.

The widget responds to the cog immediately while Alexa opens full-screen settings. The form loads saved preferences from the backend and keeps edits on the Echo until you submit them. Address lookup starts when you choose an address action. The form shows **Looking up address…** or **Updating…** while waiting for a response.

Each bin stays closed for the first half of the time between its collections, then cracks open. It opens wider at 90% or when the reminder begins, whichever comes first. If Seattle has yet to provide a previous collection date for that bin, it opens when the reminder begins. The artwork is served from the public repository at a pinned commit. The image URLs contain only bin types and lid poses.

The alert header reads **It's Garbage Day!**. Once Alexa accepts **Mark done**, a brief silent check and confetti overlay confirms the action while schedule data updates independently. A provider can supply its own short display names for trash, recycling, and food and yard waste. A stream absent from a date stays out of the reminder and the illustrated bin row.

The layout follows the glanceable text hierarchy in Alexa's calendar template and the single footer action from its action template. For supported models, still test on real hardware at the distance where people use their Show. Confirm the on-screen keyboard, reading order, silent touch, and time to show Done. The authoring and web previews can verify the layout but cannot measure physical readability or delivery. [Alexa widget templates](https://developer.amazon.com/en-US/alexa/alexa-haus/widget-responsive-templates) · [Design and accessibility guidelines](https://developer.amazon.com/en-US/alexa/alexa-haus/widget-guidelines)

## Prominence on Echo Show

Use the built-in Favorite Widget Panel and Adaptive Content on a compatible Show. These device controls are available with the free widget. The idle tile becomes a high-contrast pickup alert with a **Mark done** button.

1. On the Echo Show, say “Go to Settings” and open **Display & Appearance**. Under **Home Screen Layout**, choose **Auto Full View** if offered. **Manual View** turns off proximity switching. If your device has an **Adaptive Content** switch, turn it **On** for proximity. Keep the camera enabled and the shutter open for this mode. [Adaptive Content settings](https://digprjsurvey.amazon.com/csad/help/node/Tu43EIpglI9JevFjDn)
2. Long-press the installed **Garbage Day** tile, select **Rearrange Widgets**, and drag the tile to the most visible position. You can also swipe up in portrait or left in landscape to find **Rearrange Widgets** in the panel. If the tile is missing and listed in the **Widget Gallery**, use **+** to add **Garbage Day**. On models with Widget Shortcuts, tap the shortcut to open its widget. [Rearrange widgets](https://digprjsurvey.amazon.com/csad/help/node/G5WXK3LJF6UV4TBC) · [Drag or remove widgets](https://digprjsurvey.amazon.com/csad/help/node/G8532YE3HM6Q37SW) · [Add widgets](https://digprjsurvey.amazon.com/csad/help/node/G43W5FSE9NHDWUQV) · [Widget Shortcuts](https://digprjsurvey.amazon.com/csad/help/node/T3KG1JOHTXClybyhIa)
3. Return to Home and check the tile from nearby and across the room. Adaptive Content can show favorites up close and return to rotating Home content as you move away or after a period of time. For a widget-first default on devices with the Adaptive Content switch, turn it **Off** and select **Widget View** where offered. [How Adaptive Content works](https://digprjsurvey.amazon.com/csad/help/node/TBmEUlW1U7xwcgPvdl) · [Adaptive Content settings](https://digprjsurvey.amazon.com/csad/help/node/Tu43EIpglI9JevFjDn)

Set the layout and move the tile on each Show. The skill can refresh the installed widget remotely through Alexa's Data Store API. Alexa controls when the panel is visible. [Widget placement](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/about-widgets-and-apl.html) · [Data Store API](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/data-store-rest-api-reference.html)

- **Full-screen alert.** While a pickup is active and unacknowledged, `ShowReminderIntent` can display a full-screen reminder in a skill session with no speech directive. Try “Alexa, ask waste collection to show the trash reminder.” At other times it ends silently. This is a skill session and cannot redraw the Alexa home screen on a schedule. [APL interface](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/apl-interface.html)
- **Shortcut indicator.** Amazon's design guide describes a changed-state shortcut badge. Verify on a target model whether a third-party Data Store update can activate it before relying on it. [Widget shortcut statefulness](https://developer.amazon.com/en-US/alexa/alexa-haus/widget-guidelines#widget-shortcuts)

See the [silent visibility comparison](visibility.md) for other Alexa display surfaces and their limits.

## Optional pickup-day voice check

The pickup-day check speaks before 9 a.m. local time on the actual collection day while the reminder is active and unacknowledged. The free hosted check uses that device’s completion status. Paid hosted and self-hosted checks use the household’s shared completion status.

To add it to the existing downstairs voice-triggered Routine, edit that Routine in the Alexa mobile app and keep its current voice trigger. Place its other actions first, then add a **Custom** action with the exact text `ask Waste Collection to run the pickup day check` (without a wake word), and save. Keeping the skill action last gives earlier Routine actions time to finish before Alexa starts the skill.

To test the development skill directly, say “Alexa, ask Waste Collection to run the pickup day check” on an Echo registered to the developer account. Use **Preview this action** in the Alexa app to test the Routine’s custom action. [Amazon’s custom action guide](https://digprjsurvey.amazon.com/csad/help/node/GLXY7RFX3L5GH2VR)

## Set up the pickup-enabled development version

1. Build with `python3 scripts/package.py` and deploy the Lambda package. Use [AWS setup](aws.md) to connect the development skill. Import the new APL package with the existing endpoint retained, then rebuild the model. Reinstall the development widget on each device so the backend can register supported targets.
2. Have an AWS administrator grant the Lambda execution role `dynamodb:GetItem`, `dynamodb:PutItem`, `dynamodb:UpdateItem`, and `dynamodb:Scan` on `<stack-name>-profiles` only. Have the administrator create a Scheduler role with `lambda:InvokeFunction` on the widget Lambda only and trust `scheduler.amazonaws.com` for this account and the `<stack-name>-refresh` schedule group ARN. Deploy [the widget-state template](../infra/widget-state.yaml) in the Lambda account and region with the function ARN, that Scheduler role ARN, and `EnableRefresh=false`. The stack creates only the named table, group, and schedule. Set the function timeout to 45 seconds for cold starts, lookups, and device delivery. Preserve the existing Alexa variables, then add `WASTE_TABLE_NAME` from the stack output. Set `WASTE_SELF_HOSTED=true` only for a self-hosted instance.
3. Tap the gear on the idle widget or say “Alexa, open Waste Collection.” Type the Seattle street address on the Show for immediate setup, or choose **Use Alexa device address** after granting **Device Address** for **Garbage Day** under **More → Alexa Privacy → Manage Skill Permissions** in the Alexa app. The settings screen explains where to grant access and has a **Close** button. The backend stores the premises ID and dates for refresh. The street address is omitted from the widget data and app logs. Use **Clear saved settings** to remove the premises ID, calendar, reminder preferences, and chore names. The next scheduler tick clears the display on registered devices. [Alexa address consent](https://developer.amazon.com/en-US/docs/alexa/custom-skills/use-device-address.html)
4. Enable the schedule in the stack. It refreshes active users on a one-minute tick, reloads the Seattle calendar about every six hours, and retries device updates without a success receipt. The Scheduler is intended for a small initial deployment. The collector scans one table and must be load-tested before opening it to a larger audience.
5. For the hosted paid tier, configure the associated Alexa in-skill subscription as described in [Hosted plan and pricing](#hosted-plan-and-pricing).

### Device acceptance

## Hosted plan and pricing

The hosted plan is an annual US Alexa in-skill subscription. Set the regular price to **$4.99/year**. After the skill and subscription are certified and live, schedule a US Alexa Skill Deal at **$1.99 for one annual billing cycle** for eligible new subscribers. Amazon requires at least 24 hours of lead time to schedule a deal and says to allow up to 48 hours for activation. Amazon confirms the actual offer on the device. Raising a published $1.99 list price instead would let existing subscribers retain the lower renewal price. [Subscription billing and changes](https://developer.amazon.com/en-US/docs/alexa/in-skill-purchase/isp-faqs.html) · [Skill Deal setup](https://developer.amazon.com/en-US/docs/alexa/skill-deals/create-deals.html) · [US price limits](https://developer.amazon.com/en-US/docs/alexa/in-skill-purchase/isp-language-distribution-pricing.html)

Set `WASTE_PRODUCT_ID` to the product ID associated with this skill. For a development-only purchase test, use the test product and set `WASTE_ALLOW_TEST_ISP=true`. Settings can start Amazon's Buy or Cancel flow from an explicit tap. An accepted response prompts a fresh entitlement check. Amazon's verified expiry controls access, and Done sync turns on automatically during the paid period. At expiry, reminders and manual schedules remain available on their free per-device terms. Preferences are preserved if the customer later resubscribes. [Alexa purchase flow](https://developer.amazon.com/en-US/docs/alexa/in-skill-purchase/add-isps-to-a-skill.html) · [Entitlement API](https://developer.amazon.com/en-US/docs/alexa/custom-skills/monetize-api-reference.html)

The scheduler uses the most recently verified period end. An automatic renewal is picked up on the next Alexa interaction that checks eligibility. The app does not retain Alexa customer access tokens for background renewal. Verify the test product, account eligibility, and renewal experience on an Echo before enabling live billing.

#### Synthetic development widget check

On the development Lambda, set `WASTE_WIDGET_TEST_ENABLED=true` and grant the operator `lambda:InvokeFunction` on that function only. Keep the flag unset for production. The CLI invokes the development function in `us-east-1` with the `Trashy` profile by default.

Use `python3 scripts/widget_test.py pair` to open a five-minute pairing window for a tap on the existing widget cog. When installing a development build, use `pair-install` instead, then send one install to the intended Show. Check pairing with `python3 scripts/widget_test.py status`. After pairing, `fire` sends a silent visual test to that Show. **Mark done**, `cancel`, or a 30-minute expiry restores the regular schedule. The test has separate state from the collection calendar and completion history. If `fire` reports `deliveryConfirmed: false`, Alexa has yet to confirm delivery and the normal scheduler can retry it.

- For a development upgrade, rebuild the skill after changing the widget. On each test Show, long-press each previous Waste Collection tile and choose **Remove Widget**, or long-press its shortcut and choose **Remove**. In the authoring tool, send **Install** once per cleared Show. Each send simulates a new install, so repeated sends can leave duplicates. The current widget uses the `WastePickup` Data Store namespace and the prototype uses `WasteReminder`. [Amazon widget build and install instructions](https://developer.amazon.com/en-US/blogs/alexa/alexa-skills-kit/2023/10/alexa-apl-widgets-october-2023) · [Remove or arrange widgets](https://digprjsurvey.amazon.com/csad/help/node/G8532YE3HM6Q37SW)
- Confirm idle text, an actual shifted-week sample, active styling, and completed text on the smallest Echo Show in use and at least one large device.
- Verify **Mark done** shows **Done** as soon as Alexa accepts the update. The backend pushes the saved completion in the tap request and the scheduled refresh retries failed deliveries. In free mode, verify the second device still shows the active tile. In paid or self-hosted mode, verify the second device shows **Done** without waiting for the next refresh. Check that an event for an earlier pickup cannot complete a later pickup.
- Test manual input and optional address permission separately. Denying permission should leave typed address entry available on models that support the APL keyboard. No real address is in the fixtures.
- Save three sample names and check the next three pickup weeks, including one delayed pickup. Verify that the free tier does not display a chore name.
- Check the configured Home layout at both distances during the active alert and after **Mark done**. Record when Alexa hides the panel and whether a shortcut needs a tap.

The Seattle adapter uses the public SPU portal flow reused under MIT. Test against authorized SPU data before using it for a live address. Holiday descriptions require an unambiguous usual weekday and a matching calendar shift. [Seattle's published holiday collection schedule](https://atyourservice.seattle.gov/2026/11/19/2026-winter-holiday-waste-collection-schedule/)
