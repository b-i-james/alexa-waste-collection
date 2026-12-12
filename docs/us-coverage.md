# United States provider catalog

`backend/us_catalog.json` is a machine-readable inventory of every entry in the upstream United States section. It was generated from upstream `sources.json` and checked against the README list at revision `b42b294b254121b607909b71d505667a907e2c57`.

Rebuild it from a checkout of that revision:

```sh
python3 scripts/build_us_catalog.py --upstream /path/to/upstream --output backend/us_catalog.json
```

The generator reads upstream JSON, README text, and the AST of each direct adapter without importing it. Direct adapter field names and requiredness come from `Source.__init__`. ICS adapters take a calendar URL, with distinct entries for local programs.

`source_id` preserves the upstream source ID exactly. `id` is a unique label-derived catalog key because upstream IDs are intentionally shared across several providers. `regions` uses USPS state abbreviations. An empty list means the provider's service area is broad, provider-selected, or not bounded to one state; check the source documentation and address eligibility. State timezone values are defaults by state, with an explicit Eastern/Central/Pacific choice called out for multizone states. For an unbounded provider, timezone is intentionally left for the service address.

The catalog excludes upstream `default_params` and test fixtures. Those values can contain private routing data or sample addresses. Field hints are generic and direct users to the linked upstream documentation; provider-specific coverage caveats remind consumers to confirm eligibility within the named service area.

The [coverage CSV](us-upstream-coverage.csv) lists all 73 programs, their states or provider-defined areas, lookup requirements, and current adapter status. The [gap candidates CSV](us-provider-gap-candidates.csv) lists 35 location leads beyond the pinned catalog with evidence and verification scope.

## Pilot setup and coverage

1. Open Garbage Day settings on an Echo Show and choose **United States**.
2. Use the address saved on the Echo or enter your street, city, state, and ZIP code. Garbage Day matches the city and state to its supported providers and uses the provider's lookup to check service at the address. It opens the provider chooser when more than one local option matches. Providers that require a calendar link ask for it after the address step.
3. If automatic lookup is unavailable, use a supported calendar link or select **Create a manual schedule**. Enter the first pickup date for each bin you use and choose weekly or every other week. Select the local time zone. The hosted free plan saves the schedule and Done status for this Show. The hosted paid plan syncs both across Shows. Self-hosting includes syncing.

Setup stores the state and candidate provider IDs while the chooser is open. Street addresses and ZIP codes are kept out of setup drafts. The address goes to the matched provider for lookup. Seattle saves a premises ID, and other integrated address providers use encrypted configuration for refresh.

Manual schedules repeat the dates you enter. They do not automatically shift for holidays. Regular-weekday providers may publish holiday corrections separately.

| Adapter in the draft | Catalog entries | Validation and limits |
| --- | ---: | --- |
| Seattle Public Utilities | 1 | Existing adapter with premises lookup and holiday handling. |
| Pittsburgh | 1 | Dated pickup response exercised with synthetic fixtures. |
| New York City, San Antonio, Tallahassee | 3 | Regular weekdays exercised with synthetic fixtures. Holiday exceptions require verification. |
| ReCollect | 22 | Limited to documented HTTPS feed hosts. Synthetic fixtures cover all-day single events and simple weekly recurrence. Exceptions, overrides, timed events, and unsupported recurrence fail closed. Provider feeds still need live verification. |
| Pending adapter | 46 | Entries remain in the catalog for discovery, and manual setup is available. |

Build the Lambda with `python3 scripts/package.py --us-pilot` to include ReCollect. Non-Seattle automatic lookup requires the dedicated KMS key in [AWS setup](aws.md) because refresh may need the original provider fields. Manual schedules require no address or KMS key.
