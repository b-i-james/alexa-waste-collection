"""Transport a SMAPI upload URL through pipes and emit only the import ID."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit


# ASK's top-level launcher spawns SMAPI. Run the SMAPI entry point directly
# and set its JavaScript arguments only after reading the URL from the pipe.
SMAPI_WITH_LOCATION = """
const fs = require("node:fs");
const [entryPoint, ...options] = process.argv.slice(1);
const location = fs.readFileSync(0, "utf8");
process.argv = [process.execPath, entryPoint, ...options, "--location", location];
require(entryPoint);
"""


def run(args, failure, *, stdin=None):
    try:
        result = subprocess.run(
            args, input=stdin or "", encoding="utf-8", errors="replace",
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        )
    except OSError:
        raise SystemExit(failure) from None
    if result.returncode:
        raise SystemExit(failure)
    return result.stdout


def import_package(archive, skill_id):
    ask = shutil.which("ask")
    smapi = Path(ask).resolve().with_name("ask-smapi.js") if ask else None
    if smapi is None or not smapi.is_file() or not shutil.which("node"):
        raise SystemExit("Install the npm ASK CLI and Node.js, then configure the ASK profile.")

    authorization_failure = "SMAPI upload authorization failed. Check the active ASK profile."
    authorization = run(["node", str(smapi), "create-upload-url"], authorization_failure)
    try:
        location = json.loads(authorization)["uploadUrl"]
        # Limit the config value to URL characters without quotes, line breaks or backslashes.
        if not re.fullmatch(r"https://[a-zA-Z0-9._~:/?@!$&'()*+,;=%-]+", location):
            raise ValueError
        parsed = urlsplit(location)
        if not parsed.hostname or not parsed.query or parsed.username is not None:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise SystemExit("SMAPI did not return a valid HTTPS upload URL.") from None

    upload_failure = "SMAPI package upload failed."
    status = run(
        ["curl", "-q", "--config", "-", "--globoff", "--proto", "=https", "--fail", "--silent",
         "--output", "/dev/null", "--write-out", "%{http_code}", "--upload-file", archive],
        upload_failure, stdin=f'url = "{location}"\n',
    )
    if not re.fullmatch(r"2[0-9]{2}", status):
        raise SystemExit(upload_failure)

    command = ["import-skill-package", "--skill-id", skill_id] if skill_id else ["create-skill-package"]
    import_failure = "SMAPI import request failed. Check the ASK profile and development skill access."
    response = run(
        ["node", "-e", SMAPI_WITH_LOCATION, "--", str(smapi), *command, "--full-response"],
        import_failure, stdin=location,
    )
    try:
        result = json.loads(response)
        match = re.fullmatch(r"(?:https://api\.amazonalexa\.com)?/v1/skills/imports?/([A-Za-z0-9._-]+)",
                             result["headers"]["location"])
        if result["statusCode"] != 202 or not match:
            raise ValueError
        return match.group(1)
    except (KeyError, TypeError, ValueError):
        raise SystemExit(import_failure) from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("skill_id", nargs="?")
    args = parser.parse_args()
    print(import_package(args.archive, args.skill_id))
