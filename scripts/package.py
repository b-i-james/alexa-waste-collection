"""Build only source files required by SMAPI and Lambda."""

import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--us-pilot", action="store_true", help="Include the pinned ReCollect calendar dependencies.")
    args = parser.parse_args()
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    skill = ROOT / "skill-package"
    with ZipFile(out / "skill-package.zip", "w", ZIP_DEFLATED) as archive:
        for path in sorted(skill.rglob("*")):
            if path.suffix in {".json", ".tpl"} and not path.name.endswith(".local.json"):
                archive.write(path, path.relative_to(skill))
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


if __name__ == "__main__":
    main()
