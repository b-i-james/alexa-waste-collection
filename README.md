# Garbage Day

An open-source Alexa widget for silent Echo Show trash and recycling reminders.

In Alexa, the skill and widget are named **Garbage Day**. Say **Waste Collection** in voice commands and custom Routine actions.

The widget shows the next trash pickup, includes recycling when scheduled for the same day, and explains verified holiday changes. In the active window it displays **Take out the trash** or **Take out the trash and recycling**, with a **Mark done** button.

The hosted free tier activates at **9 a.m. local time the day before trash pickup** and keeps completion on the tapped device. The paid tier adds adjustable reminder times, one to three days of lead time, completion sync across devices on the same account, and weekly chore rotation. The self-hosted edition has the same configurable features without a subscription. All reminders expire at **9 a.m. on pickup day**.

## Build and test

Requires Python 3.11 or newer. Importing into Alexa also requires an authenticated ASK CLI, `curl`, and `jq`.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/package.py
```

[Pickup settings, visibility, and deployment](docs/next-pickup.md) · [Synthetic widget test](docs/widget-test.md) · [AWS permissions and GitHub OIDC](docs/aws.md)

Keep addresses, Alexa configuration, and credentials outside Git. Files under `.local/` and `.ask/` are ignored. Licensed under [MIT](LICENSE), with [upstream notices](backend/THIRD_PARTY_NOTICES.md).
