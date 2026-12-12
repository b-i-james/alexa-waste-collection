#!/usr/bin/env python3
"""Build the US provider inventory from a pinned upstream checkout.

Read source metadata, README links, and constructor signatures without importing provider code.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

STATES = {
    "AL": "AL", "Alabama": "AL", "AZ": "AZ", "Arizona": "AZ", "CA": "CA", "California": "CA",
    "CT": "CT", "Connecticut": "CT", "CO": "CO", "Colorado": "CO", "DE": "DE", "Delaware": "DE",
    "FL": "FL", "Florida": "FL", "GA": "GA", "Georgia": "GA", "IA": "IA", "Iowa": "IA",
    "ID": "ID", "Idaho": "ID", "IL": "IL", "Illinois": "IL", "IN": "IN", "Indiana": "IN",
    "KS": "KS", "Kansas": "KS", "KY": "KY", "Kentucky": "KY", "LA": "LA", "Louisiana": "LA",
    "MA": "MA", "Massachusetts": "MA", "MD": "MD", "Maryland": "MD", "MI": "MI", "Michigan": "MI",
    "MO": "MO", "Missouri": "MO", "MN": "MN", "Minnesota": "MN", "NC": "NC", "North Carolina": "NC",
    "NY": "NY", "New York": "NY", "OH": "OH", "Ohio": "OH", "OK": "OK", "Oklahoma": "OK",
    "OR": "OR", "Oregon": "OR", "PA": "PA", "Pennsylvania": "PA", "SC": "SC", "South Carolina": "SC",
    "TN": "TN", "Tennessee": "TN", "TX": "TX", "Texas": "TX", "VA": "VA", "Virginia": "VA",
    "WA": "WA", "Washington": "WA", "NM":"NM", "New Mexico":"NM", "Montana":"MT", "Maine":"ME", "Wisconsin":"WI", "New Hampshire":"NH", "New Jersey":"NJ", "Arkansas":"AR", "Nebraska":"NE", "South Dakota":"SD", "North Dakota":"ND", "Wyoming":"WY", "Utah":"UT", "Nevada":"NV", "West Virginia":"WV", "Vermont":"VT", "Rhode Island":"RI", "Hawaii":"HI", "Alaska":"AK", "Mississippi":"MS", "Virginia":"VA", "District of Columbia":"DC",
}
TIMEZONE = {
    "NM":"America/Denver", "MT":"America/Denver", "ME":"America/New_York", "WI":"America/Chicago", "NH":"America/New_York", "NJ":"America/New_York", "AR":"America/Chicago", "NE":"America/Chicago", "SD":"America/Chicago", "ND":"America/Chicago", "WY":"America/Denver", "UT":"America/Denver", "NV":"America/Los_Angeles", "WV":"America/New_York", "VT":"America/New_York", "RI":"America/New_York", "HI":"Pacific/Honolulu", "AK":"America/Anchorage", "MS":"America/Chicago", "DC":"America/New_York",
    "AL":"America/Chicago", "AZ":"America/Phoenix", "CA":"America/Los_Angeles", "CT":"America/New_York",
    "CO":"America/Denver", "DE":"America/New_York", "FL":"America/New_York", "GA":"America/New_York",
    "IA":"America/Chicago", "ID":"America/Boise", "IL":"America/Chicago", "IN":"America/Indiana/Indianapolis",
    "KS":"America/Chicago", "KY":"America/Kentucky/Louisville", "LA":"America/Chicago", "MA":"America/New_York",
    "MD":"America/New_York", "MI":"America/Detroit", "MO":"America/Chicago", "MN":"America/Chicago",
    "NC":"America/New_York", "NY":"America/New_York", "OH":"America/New_York", "OK":"America/Chicago",
    "OR":"America/Los_Angeles", "PA":"America/New_York", "SC":"America/New_York", "TN":"America/Chicago",
    "TX":"America/Chicago", "VA":"America/New_York", "WA":"America/Los_Angeles",
}
MULTIZONE = {"FL":"America/New_York (Eastern Time choice; state spans two zones)",
             "ID":"America/Boise (Mountain Time choice; state spans two zones)",
             "IN":"America/Indiana/Indianapolis (Eastern Time choice; state spans two zones)",
             "KY":"America/Kentucky/Louisville (Eastern Time choice; state spans two zones)",
             "MI":"America/Detroit (Eastern Time choice; state spans two zones)",
             "OR":"America/Los_Angeles (Pacific Time choice; state spans two zones)",
             "TN":"America/Chicago (Central Time choice; state spans two zones)",
             "TX":"America/Chicago (Central Time choice; state spans two zones)"}
NATIONAL = {"republicservices_com", "wm_com", "vogeldisposal_com", "millvalleyrefuse_com", "communitywastedisposal_com"}
REGION_OVERRIDES = {
    "City of Bloomington":"IN", "City of Cambridge":"MA", "Baltimore County":"MD", "Community Waste Disposal (CWD)":"TX", "City of Oklahoma City":"OK",
    "City of Pittsburgh":"PA", "City of Plano":"TX", "City of San Antonio":"TX",
    "City of San Diego":"CA", "City of Tallahassee":"FL", "ReCollect":None,
    "Recology San Francisco":"CA", "Recycle By City":None, "Recycle Coach":None,
    "Republic Services":None, "Rogue Disposal & Recycling (Medford, OR)":"OR",
    "Round Rock Texas":"TX", "Seattle Public Utilities":"WA", "University Park, TX":"TX",
    "Vogel Disposal Service":None, "Waste Connections":None, "Waste Management (WM)":None,
    "Community Waste Disposal (CWD)":"TX", "Mill Valley Refuse Service":"CA",
}
ALIASES = {"AL":"AL","AZ":"AZ","CA":"CA","CT":"CT","CO":"CO","DE":"DE","FL":"FL","GA":"GA","IA":"IA","ID":"ID","IL":"IL","IN":"IN","KS":"KS","KY":"KY","LA":"LA","MA":"MA","MD":"MD","MI":"MI","MO":"MO","MN":"MN","NC":"NC","NY":"NY","OH":"OH","OK":"OK","OR":"OR","PA":"PA","SC":"SC","TN":"TN","TX":"TX","VA":"VA","WA":"WA"}

def regions(title: str, module: str) -> list[str]:
    if title in REGION_OVERRIDES:
        v = REGION_OVERRIDES[title]
        return [v] if v else []
    # State names and postal abbreviations in the provider title are the reproducible signal.
    for name, code in sorted(STATES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", title):
            return [code]
    return []

def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def build(upstream: Path) -> dict:
    base = upstream / "custom_components/waste_collection_schedule"
    sources = json.loads((base / "sources.json").read_text())
    rev = "b42b294b254121b607909b71d505667a907e2c57"
    readme = (upstream / "README.md").read_text()
    sec = readme.split("<summary>United States of America</summary>", 1)[1].split("</details>", 1)[0]
    readme_links = dict(re.findall(r"^- \[([^]]+)\]\((/doc/[^)]+)\)", sec, re.M))
    rows = sources["United States of America"]
    if len(rows) != 73 or len(readme_links) != len(rows):
        raise ValueError(f"Expected 73 USA rows in both sources.json and README, got {len(rows)} and {len(readme_links)}")
    if set(readme_links) != {r["title"] for r in rows}:
        raise ValueError("README titles and sources.json titles differ")
    providers = []
    used = set()
    for row in rows:
        title, module, sid = row["title"], row["module"], row["id"]
        rid = slug(title)
        if rid in used: raise ValueError(f"duplicate generated id: {rid}")
        used.add(rid)
        rs = regions(title, module)
        direct = module != "ics"
        kind = "direct" if direct else ("ics_shared_adapter" if sid in {"ics_recollect", "ics_recyclebycity_com"} else "ics_only")
        doc = f"https://github.com/mampfes/hacs_waste_collection_schedule/blob/{rev}{readme_links[title]}"
        fields = []
        if kind == "direct":
            # Source constructor signature is the adapter's machine-readable public input contract.
            import ast
            source_file = base / "waste_collection_schedule/source" / f"{module}.py"
            try:
                tree = ast.parse(source_file.read_text())
                cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Source")
                init = next(n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "__init__")
                args = init.args.args[1:]
                defaults = [None] * (len(args) - len(init.args.defaults)) + init.args.defaults
                required_count = len(args) - len(init.args.defaults)
                for index, (arg, default) in enumerate(zip(args, defaults)):
                    key = arg.arg
                    if module == "seattle_gov" and key == "street_address": key = "address"
                    label = key.replace("_", " ").capitalize()
                    fields.append({"id":key,"label":label,"required":index < required_count,
                                   "hint":f"Enter the {label.lower()} specified by the provider documentation."})
            except (OSError, StopIteration, SyntaxError):
                fields = [{"id":"address","label":"Service address","required":True,
                           "hint":"Enter the service address requested by the provider documentation."}]
        elif kind == "ics_shared_adapter":
            fields = [{"id":"url","label":"Calendar URL","required":True,
                       "hint":"Use the provider's calendar URL; do not use a private sample address."}]
        else:
            fields = [{"id":"url","label":"Calendar URL","required":True,
                       "hint":"Use the provider's published ICS calendar URL."}]
        item = {"id":rid,"source_id":sid,"label":title,"module":module,"adapter_kind":kind,
                "regions":rs,"fields":fields,"source_docs":doc,
                "coverage_caveat":f"{title} coverage is limited to its listed or provider-selected service area; verify the service address is eligible."}
        # Only public region/service selectors are safe to preserve as routing constants.
        # Never carry IDs, URLs, addresses, tokens, or arbitrary upstream defaults forward.
        approved = {k: v for k, v in row.get("default_params", {}).items()
                    if k in {"city", "state", "service"} and isinstance(v, str)
                    and v and not re.search(r"\d|https?://|@", v)}
        if approved:
            item["defaults"] = approved
            for field in fields:
                if field["id"] in approved:
                    field["required"] = False
        if rs:
            state=rs[0]; item["timezone"]=MULTIZONE.get(state,TIMEZONE.get(state,"America/New_York"))
        else:
            item["timezone"]="Unknown; choose the local timezone for the service address."
        providers.append(item)
    return {"source_revision":rev,"providers":providers}

def main() -> None:
    p=argparse.ArgumentParser(); p.add_argument("--upstream",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); a.output.write_text(json.dumps(build(a.upstream),indent=2,ensure_ascii=False)+"\n")
if __name__ == "__main__": main()
