"""Build only source files required by SMAPI and Lambda."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    skill = ROOT / "skill-package"
    with ZipFile(out / "skill-package.zip", "w", ZIP_DEFLATED) as archive:
        for path in sorted(skill.rglob("*")):
            if path.suffix in {".json", ".tpl"} and not path.name.endswith(".local.json"):
                archive.write(path, path.relative_to(skill))
    with ZipFile(out / "lambda.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(ROOT / "backend/handler.py", "handler.py")
        for path in sorted((ROOT / "backend").iterdir()):
            if path.name != "handler.py" and path.suffix in {".py", ".json", ".md"}:
                archive.write(path, path.relative_to(ROOT))


if __name__ == "__main__":
    main()
