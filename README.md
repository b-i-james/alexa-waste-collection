# Garbage Day

An open-source Alexa widget for silent Echo Show trash and recycling reminders.

In Alexa, the skill and widget are named **Garbage Day**. Say **Waste Collection** in voice commands and custom Routine actions.

The widget shows the next collection date, illustrates the bins due that day, and explains verified holiday changes. It covers trash, recycling, and food and yard waste. The active reminder names the bins to take out and shows **Mark done**.

The US pilot draft includes a country-first Echo Show setup and the [US provider catalog](docs/us-coverage.md). Every US location can use a free manual weekly or every-other-week schedule. The hosted paid tier syncs a manual schedule and Done status across Shows. See the [US provider discovery report](docs/us-provider-discovery.md) for routes to expand automatic coverage.

The hosted free tier activates at **9 a.m. local time the day before trash pickup** and keeps completion on the tapped device. The paid tier adds adjustable reminder times, one to three days of lead time, completion sync across devices on the same account, and weekly chore rotation. The self-hosted edition has the same configurable features without a subscription. All reminders expire at **9 a.m. on pickup day**.

## Build and test

Requires Python 3.11 or newer. Importing into Alexa also requires an authenticated ASK CLI, `curl`, and `jq`.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/package.py
```

[Pickup settings, visibility, and deployment](docs/next-pickup.md) · [Synthetic widget test](docs/widget-test.md) · [AWS permissions and GitHub OIDC](docs/aws.md)

[Privacy policy](https://b-i-james.github.io/alexa-waste-collection/privacy/)

Keep addresses, Alexa configuration, and credentials outside Git. Files under `.local/` and `.ask/` are ignored. Licensed under [MIT](LICENSE), with [upstream notices](backend/THIRD_PARTY_NOTICES.md).
