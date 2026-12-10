# Silent alert visibility on Echo Show

The skill needs to make a household-specific pickup alert obvious from activation until it is marked done or expires. Device settings, sleep and whatever else is on screen still govern what users see.

| Surface | What it can do | Limit for this reminder |
| --- | --- | --- |
| Installed skill widget | Switch to a high-contrast alert and show **Mark done** without speech. Pin or favorite the widget where the model supports it. | A visible panel gives the full alert. A shortcut may require a tap. Alexa controls placement and the skill cannot force a widget into view. |
| Adaptive Content on compatible Shows | Reveal favorite widgets when someone approaches. | Useful with the pinned widget. The across-room view can still display photos, news or recommendations. Test both distances with the household's firmware. |
| Echo Show 16 Screen Styles | Use the built-in Family Organizer, Smart Home dashboard or Photos surface. | Amazon documents those built-in layouts and a favorites bar. It does not document an insertion point for an arbitrary, scheduled third-party alert. |
| Proactive Suggestion Home Card | Schedule a text card for Alexa's rotating home feed without relying on an installed widget. | Amazon requires preview access, a live custom skill and approval for the card. Alexa chooses whether to show it, and the documented policy excludes personalized content. |
| Alexa Smart Properties persistent visual alerts | Take over a supported Echo Show until dismissal or expiration. | The API is for registered Smart Properties partners and managed units. It is separate from the consumer Alexa skill. |
| Occupancy Routine and full-screen skill view | On a supported Show, presence can start a Routine. The dedicated trash intent returns a full-screen visual alert during the active, unacknowledged interval. | Test actual device delivery, whether the development skill is available to that Routine, display duration and sound. The full-screen view is session-scoped. |
| APL Entity Sensing and Smart Motion | Respond to proximity in open APL experiences on supported devices. The Show 10 can turn toward the primary user. | These extensions act within APL. They do not start a session from idle or override the home screen. |
| Alexa Notes, Calendar and Reminders & Tasks | A native note can be pinned locally, and a calendar or task widget can show upcoming dates. | Useful as a manual backup. The skill has no documented way to pin a native note and clear it on acknowledgment. Standard Alexa reminders can speak, and proactive notifications can chime. |
| Photo Frame, Fire TV and browser | A reminder image can be manually shown as a photo. A dedicated display can show a full-screen web dashboard. | Echo Show Photo Frame can run up to three hours and hides ordinary home content. No documented custom-skill API keeps a browser or Fire TV page foregrounded across the alert window. |
| Phone push | An Alexa Routine can send a quiet phone push if the phone settings allow it. | A second channel, separate from the Show home screen. Skill-driven custom Routine triggers require the developer preview. |
| Dedicated lamp or separate static display | A smart-home controller can hold a dedicated lamp in a steady color or update a sign until the alert is acknowledged. | Requires an explicitly selected home automation or display. Alexa has no documented custom-skill API for setting its own light bar. |

## Shortlist

1. Pin the widget on the largest Show and compare visibility with Adaptive Content on and off.
2. Try a presence Routine on one compatible Show that invokes “Ask Waste Collection to show the trash reminder.” Observe it before activation, while active and after completion. Check for system sounds as well as skill speech.
3. For an indicator that stays visible regardless of Alexa's screen, use a dedicated steady-color lamp. A controller can gate it on the same active and unacknowledged state as the widget. A separate display can show the full text if the physical cue must spell out the task.

## Amazon and integration references

- [Widget placement and lifecycle](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/about-widgets-and-apl.html) and [shortcut indicators](https://developer.amazon.com/en-US/alexa/alexa-haus/widget-guidelines#widget-shortcuts)
- [Adaptive Content](https://digprjsurvey.amazon.com/csad/help/node/T19ngFXCz1hQLePzXr) and [Echo Show 16 Screen Styles](https://www.aboutamazon.com/news/devices/echo-show-16-smart-display)
- [Consumer Home Card requirements](https://developer.amazon.com/en-US/docs/alexa/custom-skills/add-content-home-screen.html) and [Smart Properties persistent visual alerts](https://developer.amazon.com/en-US/docs/alexa/alexa-smart-properties/multimodal-experience.html)
- [Occupancy Routines](https://digprjsurvey.amazon.com/csad/help/node/GCDDK2AGHRZS6N5X), [Routine actions](https://digprjsurvey.amazon.com/csad/help/node/GJWYQVSUF3W9V7N9), [APL Entity Sensing](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/apl-ext-entity-sensing.html) and [APL Smart Motion](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/apl-ext-smart-motion.html)
- [Native Notes](https://digprjsurvey.amazon.com/csad/help/node/GSZP2YNUQGGUTYKJ), [Reminders & Tasks](https://digprjsurvey.amazon.com/csad/help/node/T30e4eImkYHXKiYbvr), [Proactive Event sound](https://github.com/alexa-samples/proactive-events-demo) and [Photo Frame duration](https://digprjsurvey.amazon.com/csad/help/node/GGKS6H2A3AQWJWYL)
- [Custom Routine triggers](https://developer.amazon.com/en-US/docs/alexa/routines/introduction-to-custom-trigger-for-routines.html) and [Home Assistant Alexa integration](https://www.home-assistant.io/integrations/alexa.smart_home/)
