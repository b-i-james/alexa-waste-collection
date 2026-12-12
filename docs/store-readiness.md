# Garbage Day store readiness

Garbage Day is a free US Alexa skill with an optional annual in-skill subscription, **Garbage Day Plus**. A compatible Echo Show is required for the widget and on-device schedule setup. Manual weekly or every-other-week setup is available throughout the US. Automatic lookup depends on a supported provider and eligible service address. [US coverage and provider limits](us-coverage.md)

## Build and validate the development listing

The default package keeps purchases disabled. Use the paid store build with the dedicated Alexa-facing Lambda and keep test entitlements on the development skill.

```sh
python3 scripts/package.py --us-pilot
python3 scripts/package.py --us-pilot --paid-store --alexa-lambda-arn "$WASTE_ALEXA_ENDPOINT_ARN"
```

The second command produces `dist/skill-package-paid.zip` and `dist/lambda.zip` with the US pilot dependencies. Deploy the Lambda package before running the import helper. To import the paid manifest to an existing development skill, use:

```sh
WASTE_ALEXA_ENDPOINT_ARN="$WASTE_ALEXA_ENDPOINT_ARN" scripts/import-widget.sh --paid-store "$SKILL_ID"
ask smapi submit-skill-validation --skill-id "$SKILL_ID" --stage development --locales en-US
ask smapi get-skill-validations --skill-id "$SKILL_ID" --stage development --validation-id '~mostRecent'
```

Wait for the import and interaction model build to complete before running validation. You can also use **Certification → Validation** in the Alexa developer console. Validation checks the development listing before certification. [Validation API](https://developer.amazon.com/en-US/docs/alexa/smapi/skill-validation-api.html)

The public listing uses the existing GitHub Pages site. Publish `docs/terms/index.html` at `/terms/`, and copy the four files in `docs/store-assets/` to `/store-assets/` under the same project site. Verify that the privacy and terms URLs and each image URL return HTTP 200 without sign-in. The 108×108 and 512×512 transparent skill icons can also serve as subscription icons. The Widget Gallery uses a 450×450 icon and one representative 328×552 preview with sample data. [Store metadata requirements](https://developer.amazon.com/en-US/docs/alexa/devconsole/launch-your-skill.html) · [Widget asset dimensions](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/apl-package-reference.html)

## Echo Show and purchase checks

- Use an en-US Echo Show with widget support. Add Garbage Day, open it by voice and by tapping the gear, then make a manual schedule for an active pickup. Verify the date and bin list, silent reminder and touch actions, and the Done state. Try voice Help, denied address permission, data deletion, and automatic lookup with an eligible provider and address.
- On two Shows with the same Alexa account, confirm free manual settings and Done status are per device. With a verified Plus entitlement, confirm the schedule and Done status sync, reminder timing can change, and a configured chore rotates weekly.
- Associate the annual US in-skill subscription with the development skill and configure its product ID and test-entitlement mode in the Alexa Lambda. Set the list price to $4.99/year. Amazon quotes the price and terms at checkout. Test decline, successful purchase, cancel by voice, refund guidance, and expiry. Verify that Plus activates only after Amazon confirms access and that free reminders remain available after expiry. Test purchases in Amazon's development or official beta test tools are free to testers. [ISP test guide](https://developer.amazon.com/en-US/docs/alexa/in-skill-purchase/isp-test-guide.html)
