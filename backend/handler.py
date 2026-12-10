"""Development-only endpoint for the synthetic Echo Show widget."""

import json
import logging
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen

NAMESPACE = "WasteReminder"
KEY = "state"
COMPLETE_EVENT = "waste-reminder:complete"
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def post_json(request):
    with urlopen(request, timeout=3) as response:
        return json.load(response)


def complete(user_id):
    auth = post_json(Request(
        "https://api.amazon.com/auth/o2/token",
        data=urlencode({
            "grant_type": "client_credentials",
            "client_id": os.environ["ALEXA_CLIENT_ID"],
            "client_secret": os.environ["ALEXA_CLIENT_SECRET"],
            "scope": "alexa::datastore",
        }).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    ))
    result = post_json(Request(
        "https://api.amazonalexa.com/v1/datastore/commands",
        data=json.dumps({
            "target": {"type": "USER", "id": user_id},
            "commands": [{
                "type": "PUT_OBJECT",
                "namespace": NAMESPACE,
                "key": KEY,
                "content": {"status": "completed"},
            }],
        }).encode(),
        headers={
            "Authorization": "Bearer " + auth["access_token"],
            "Content-Type": "application/json",
        },
    ))
    deliveries = result["results"]
    successes = sum(item["type"] == "SUCCESS" for item in deliveries)
    LOGGER.info("Widget completion delivered to %s/%s targets", successes, len(deliveries))


def lambda_handler(event, _context):
    system = event.get("context", {}).get("System", {})
    if system.get("application", {}).get("applicationId") != os.environ["ALEXA_SKILL_ID"]:
        raise PermissionError("Unexpected Alexa skill")

    request = event["request"]
    request_type = request["type"]
    if (request_type == "Alexa.Presentation.APL.UserEvent"
            and request.get("arguments") == [COMPLETE_EVENT]):
        complete(system["user"]["userId"])

    response = {}
    if request_type in {"Alexa.Presentation.APL.UserEvent", "LaunchRequest", "IntentRequest"}:
        response["shouldEndSession"] = True
    return {"version": "1.0", "response": response}
