#!/usr/bin/env python3
"""Run the development widget test flow through synchronous Lambda invokes."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile


FUNCTION_NAME = "alexa-waste-collection-widget-operator"
REGION = "us-east-1"
PROFILE = "Trashy"
COMMANDS = ("pair", "pair-install", "status", "fire", "cancel")
ALLOWED_FIELDS = {
    "status",
    "expiresAt",
    "deliveryConfirmed",
}
EXPECTED_STATUSES = {
    "disabled",
    "unpaired",
    "pairing",
    "paired",
    "active",
}


class InvokeError(Exception):
    pass


def aws_executable():
    found = shutil.which("aws")
    if found:
        return found
    fallback = "/opt/homebrew/bin/aws"
    if os.path.isfile(fallback) and os.access(fallback, os.X_OK):
        return fallback
    raise InvokeError("AWS CLI not found on PATH or at /opt/homebrew/bin/aws.")


def identity_hash(path):
    try:
        with open(path, encoding="utf-8") as identity_file:
            if os.fstat(identity_file.fileno()).st_mode & 0o077:
                raise InvokeError("Identity file must be private (chmod 600).")
            identity = json.load(identity_file)
    except (OSError, ValueError) as error:
        raise InvokeError("Could not read a valid private identity file.") from error
    if (not isinstance(identity, dict) or set(identity) != {"userId", "deviceId"}
            or any(not isinstance(identity[key], str) or not identity[key] for key in identity)):
        raise InvokeError("Identity file must contain nonempty userId and deviceId strings.")
    data = json.dumps([identity["userId"], identity["deviceId"]], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def invoke(command, profile, expected_target_hash=None):
    payload_event = {"action": "widget-test", "command": command}
    if expected_target_hash is not None:
        payload_event["expectedTargetHash"] = expected_target_hash
    event = json.dumps(payload_event, separators=(",", ":"))
    with tempfile.NamedTemporaryFile(prefix="widget-test-", suffix=".json") as payload:
        args = [
            aws_executable(), "lambda", "invoke",
            "--function-name", FUNCTION_NAME,
            "--invocation-type", "RequestResponse",
            "--region", REGION,
            "--profile", profile,
            "--cli-binary-format", "raw-in-base64-out",
            "--payload", event,
            payload.name,
        ]
        try:
            result = subprocess.run(args, text=True, capture_output=True, check=False)
        except OSError as error:
            raise InvokeError(f"Could not start AWS CLI: {error}") from error
        if result.returncode:
            detail = result.stderr.strip().splitlines()
            raise InvokeError(detail[-1] if detail else "AWS CLI invoke failed.")
        try:
            metadata = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise InvokeError("AWS CLI returned invalid invoke metadata.") from error
        if metadata.get("FunctionError"):
            raise InvokeError("Lambda reported a function error.")
        if metadata.get("StatusCode") != 200:
            raise InvokeError("Lambda did not return HTTP status 200.")
        payload.seek(0)
        try:
            response = json.load(payload)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise InvokeError("Lambda returned invalid JSON.") from error
    if not isinstance(response, dict) or response.get("status") not in EXPECTED_STATUSES:
        raise InvokeError("Lambda returned an unexpected widget-test status.")
    return {key: value for key, value in response.items() if key in ALLOWED_FIELDS}


def print_response(response):
    print(json.dumps(response, indent=2, sort_keys=True))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--profile", default=PROFILE, help=f"AWS profile (default: {PROFILE})")
    parser.add_argument("--identity-file", help="Private JSON file with the verified userId and deviceId")
    args = parser.parse_args(argv)
    try:
        is_pair = args.command in {"pair", "pair-install"}
        if is_pair != bool(args.identity_file):
            raise InvokeError("--identity-file is required only for pair and pair-install.")
        digest = identity_hash(args.identity_file) if is_pair else None
        response = invoke(args.command, args.profile, digest)
        if args.command == "pair" and response["status"] == "pairing":
            print("Tap the widget cog on the chosen Show within five minutes.", file=sys.stderr)
        if args.command == "pair-install" and response["status"] == "pairing":
            print("Send one widget install to the chosen Show within five minutes.", file=sys.stderr)
        if args.command == "fire" and response.get("status") in {"disabled", "pairing", "unpaired"}:
            print("Nothing was sent because the Show is not paired.", file=sys.stderr)
        if args.command == "fire" and response.get("status") == "active" and response.get("deliveryConfirmed") is False:
            print("Preview saved; device delivery is awaiting a scheduled retry.", file=sys.stderr)
        print_response(response)
        return 0
    except InvokeError as error:
        print(f"widget-test: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
