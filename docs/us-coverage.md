# United States provider catalog

`backend/us_catalog.json` is a machine-readable inventory of every entry in the upstream United States section. It was generated from upstream `sources.json` and checked against the README list at revision `b42b294b254121b607909b71d505667a907e2c57`.

Rebuild it from a checkout of that revision:

```sh
python3 scripts/build_us_catalog.py --upstream /path/to/upstream --output backend/us_catalog.json
```

The generator reads JSON and README text only. It does not import provider modules. Direct adapter field names and requiredness come from each adapter's `Source.__init__` AST signature. ICS-only and shared ICS adapters take a calendar URL; city-specific provider IDs remain distinct catalog entries.

`source_id` preserves the upstream source ID exactly. `id` is a unique label-derived catalog key because upstream IDs are intentionally shared across several providers. `regions` uses USPS state abbreviations. An empty list means the provider's service area is broad, provider-selected, or not bounded to one state; check the source documentation and address eligibility. State timezone values are defaults by state, with an explicit Eastern/Central/Pacific choice called out for multizone states. For an unbounded provider, timezone is intentionally left for the service address.

The catalog excludes upstream `default_params` and test fixtures. Those values can contain private routing data or sample addresses. Field hints are generic and direct users to the linked upstream documentation; provider-specific coverage caveats remind consumers to confirm eligibility within the named service area.
