import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class USCatalogFixtureTests(unittest.TestCase):
    def test_catalog_has_exact_pinned_upstream_inventory_shape(self):
        catalog = json.loads((ROOT / "backend/us_catalog.json").read_text())
        providers = catalog["providers"]
        self.assertEqual(catalog["source_revision"], "b42b294b254121b607909b71d505667a907e2c57")
        self.assertEqual(len(providers), 73)
        self.assertEqual(len({p["id"] for p in providers}), 73)
        self.assertTrue(all(p["source_id"] and p["module"] and p["source_docs"] for p in providers))
        self.assertEqual(len({p["module"] for p in providers}), 39)
        self.assertTrue(any(p["label"] == "Seattle Public Utilities" and p["source_id"] == "seattle_gov" for p in providers))

    def test_fields_are_safe_and_machine_readable(self):
        providers = json.loads((ROOT / "backend/us_catalog.json").read_text())["providers"]
        for p in providers:
            self.assertIn(p["adapter_kind"], {"direct", "ics_only", "ics_shared_adapter"})
            self.assertIsInstance(p["regions"], list)
            self.assertTrue(all(re.fullmatch(r"[A-Z]{2}", s) for s in p["regions"]))
            for field in p["fields"]:
                self.assertEqual(set(field), {"id", "label", "required", "hint"})
                self.assertIsInstance(field["required"], bool)
                self.assertTrue(field["label"] and field["hint"])
            self.assertNotIn("default_params", p)
            for key, value in p.get("defaults", {}).items():
                self.assertIn(key, {"city", "state", "service"})
                self.assertIsInstance(value, str)
                self.assertFalse(re.search(r"\d|https?://|@", value))
            self.assertIn("coverage_caveat", p)

    def test_seattle_adapter_contract(self):
        providers = json.loads((ROOT / "backend/us_catalog.json").read_text())["providers"]
        p = next(p for p in providers if p["source_id"] == "seattle_gov")
        self.assertEqual(p["regions"], ["WA"])
        self.assertEqual([(f["id"], f["required"]) for f in p["fields"]], [("address", True), ("prem_code", False)])


if __name__ == "__main__":
    unittest.main()
