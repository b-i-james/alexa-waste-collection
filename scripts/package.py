"""Build only source files required by SMAPI and Lambda."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--us-pilot", action="store_true", help="Include the pinned ReCollect calendar dependencies.")
    parser.add_argument("--alexa-lambda-arn", default=os.getenv("WASTE_ALEXA_ENDPOINT_ARN"),
                        help="Set both Alexa endpoints to the dedicated Alexa Lambda.")
    parser.add_argument("--paid-store", action="store_true",
                        help="Build a skill-package-paid.zip with the hosted in-skill subscription enabled.")
    args = parser.parse_args()
    skill = ROOT / "skill-package"
    manifest = skill_manifest(skill / "skill.json", args.alexa_lambda_arn, args.paid_store)
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    skill_zip = "skill-package-paid.zip" if args.paid_store else "skill-package.zip"
    with ZipFile(out / skill_zip, "w", ZIP_DEFLATED) as archive:
        for path in sorted(skill.rglob("*")):
            if path.suffix in {".json", ".tpl"} and not path.name.endswith(".local.json"):
                relative = path.relative_to(skill)
                if relative == Path("skill.json"):
                    archive.writestr(str(relative), json.dumps(manifest))
                else:
                    archive.write(path, relative)
    with TemporaryDirectory(prefix="garbage-day-deps-") as target:
        dependencies = Path(target)
        if args.us_pilot:
            subprocess.run([
                sys.executable, "-m", "pip", "install", "--target", target, "--no-compile",
                "--only-binary=:all:", "--require-hashes", "-r", str(ROOT / "requirements-us-pilot.txt"),
            ], check=True)
        with ZipFile(out / "lambda.zip", "w", ZIP_DEFLATED) as archive:
            archive.write(ROOT / "backend/handler.py", "handler.py")
            for path in sorted((ROOT / "backend").iterdir()):
                if path.name != "handler.py" and path.suffix in {".py", ".json", ".md"}:
                    archive.write(path, path.relative_to(ROOT))
            for path in sorted(dependencies.rglob("*")):
                if path.is_file() and "bin" not in path.relative_to(dependencies).parts:
                    archive.write(path, path.relative_to(dependencies))


def skill_manifest(path, arn, paid_store=False):
    package = json.loads(path.read_text(encoding="utf-8"))
    manifest = package["manifest"]
    if arn:
        match = re.fullmatch(
            r"arn:aws:lambda:[a-z0-9-]+:[0-9]{12}:function:([A-Za-z0-9_-]+)(?::[A-Za-z0-9_-]+)?",
            arn,
        )
        if not match or match.group(1) in {
            "alexa-waste-collection-widget-operator", "alexa-waste-collection-widget-scheduler",
        }:
            raise ValueError("Use the ARN of the dedicated Alexa Lambda as the skill endpoint.")
        manifest["apis"]["custom"]["endpoint"] = {"uri": arn}
        manifest["events"]["endpoint"] = {"uri": arn}
    if paid_store:
        manifest["privacyAndCompliance"]["allowsPurchases"] = True
        publishing = manifest["publishingInformation"]
        publishing["locales"]["en-US"]["description"] += (
            "\n\nThe optional Garbage Day Plus annual subscription adds adjustable reminders, "
            "weekly chore rotation, and sync for manual schedules and Done status across Shows on the same Alexa account."
        )
        publishing["testingInstructions"] += (
            " For Plus in development, try ‘Alexa, ask Garbage Day to buy the Garbage Day subscription’ "
            "and decline, then accept. Verify Amazon confirms access and manual schedule and Done sync on two Shows. "
            "Ask Garbage Day to ‘cancel my Garbage Day subscription’ and ‘get a refund for Garbage Day subscription’. "
            "Verify the Amazon flows, access through the paid period after cancellation, and free reminders after expiry."
        )
    return package


if __name__ == "__main__":
    main()
