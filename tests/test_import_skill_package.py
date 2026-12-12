import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/import_skill_package.py"
URL = "https://test-bucket.s3.amazonaws.com/skill.zip?X-Amz-Signature=synthetic-sentinel"
ASK_SMAPI = """
const {execFileSync} = require("node:child_process");
const assert = require("node:assert/strict");
const args = process.argv.slice(2);
const normalUrl = "__TEST_URL__";
assert(!Object.values(process.env).some(value => value.includes(normalUrl)));
const url = process.env.TEST_INJECTION ? normalUrl + '"\\nverbose\\n"' : normalUrl;
if (args[0] === "create-upload-url") {
    console.log(JSON.stringify({uploadUrl: url}));
} else {
    assert.equal(args[args.indexOf("--location") + 1], url);
    const cmdline = execFileSync("ps", ["-ww", "-p", String(process.pid), "-o", "args="], {encoding:"utf8"});
    assert(!cmdline.includes(url));
    assert.equal(args[0], process.env.TEST_SMAPI_COMMAND);
    assert(args.includes("--full-response"));
    if (args[0] === "import-skill-package") {
        assert.equal(args[args.indexOf("--skill-id") + 1], "test-skill");
    }
    console.error("Synthetic ASK error echo", url);
    if (process.env.TEST_IMPORT_FAILURE) {
        console.log(url);
        process.exit(1);
    }
    console.log(JSON.stringify({statusCode:202, headers:{location:"/v1/skills/imports/mock-receipt"}, body:{url}}));
}
"""
CURL = r"""
import os, sys
url = "__TEST_URL__"
assert not any(url in value for value in os.environ.values())
assert url not in " ".join(sys.argv)
assert sys.stdin.read() == 'url = "' + url + '"\n'
assert sys.argv[1] == "-q" and sys.argv[sys.argv.index("--config") + 1] == "-"
print("Synthetic curl error echo", url, file=sys.stderr)
sys.stdout.write("200")
"""


@unittest.skipUnless(shutil.which("node") and shutil.which("ps"), "requires Node.js and ps")
class ImportSkillPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        (directory / "ask").write_text("#!/bin/sh\nexit 99\n")
        (directory / "ask-smapi.js").write_text(ASK_SMAPI.replace("__TEST_URL__", URL))
        (directory / "curl").write_text(f"#!{sys.executable}\n" + CURL.replace("__TEST_URL__", URL))
        for name in ("ask", "curl"):
            (directory / name).chmod(0o700)
        self.env = {
            **os.environ,
            "PATH": f"{directory}{os.pathsep}{os.environ['PATH']}",
            "TEST_SMAPI_COMMAND": "create-skill-package",
        }

    def run_import(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "skill.zip", *args],
            env=self.env, capture_output=True, text=True, check=False,
        )

    def test_create_and_import_keep_the_upload_url_in_pipes(self):
        for args, command in [((), "create-skill-package"), (("test-skill",), "import-skill-package")]:
            with self.subTest(command=command):
                self.env["TEST_SMAPI_COMMAND"] = command
                result = self.run_import(*args)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "mock-receipt\n")
                self.assertEqual(result.stderr, "")

    def test_failure_discards_ask_output(self):
        self.env["TEST_IMPORT_FAILURE"] = "1"
        result = self.run_import()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "SMAPI import request failed. Check the ASK profile and development skill access.\n")

    def test_url_cannot_inject_curl_config(self):
        self.env["TEST_INJECTION"] = "1"
        result = self.run_import()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "SMAPI did not return a valid HTTPS upload URL.\n")
