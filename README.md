# Alexa Waste Collection

An open-source Alexa widget prototype for silent Echo Show waste collection reminders.

The widget displays “Take out the trash” or “Take out the trash and recycling.” A tap on **Mark done** sends an inline Alexa event. The development Lambda requests a Data Store update for the Echo devices associated with that Alexa user.

This phase uses synthetic data and manual activation and expiration. The planned service uses municipal pickup dates, including holiday changes. By default, the window opens at **8 a.m. local time the day before trash pickup** and closes at **9 a.m. on pickup day**. Address and reminder times will be configurable in the completed service.

## Run the proof of concept

Requires Python 3.11 or newer. Importing into Alexa also requires an authenticated ASK CLI, `curl`, and `jq`.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/package.py
```

[Development setup and device test](docs/widget-test.md) · [Feasibility, licensing, and costs](docs/feasibility.md) · [AWS permissions and GitHub OIDC](docs/aws.md)

Keep addresses, Alexa configuration, and credentials outside Git. Files under `.local/` and `.ask/` are ignored. The [MIT license](LICENSE) permits a free self-hosted edition.
