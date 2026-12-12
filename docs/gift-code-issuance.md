# Issuing the initial gift codes

Each code grants Plus for 365 days starting at redemption. A code is an unauthenticated bearer credential: anyone who possesses it can redeem it once. Protect the file as a secret. No recipient email is stored and this grant does not automatically renew.

Run from a trusted machine with boto3 installed and an explicitly selected release AWS profile, region, and DynamoDB table. Supply the same 64-hex-character WASTE_GIFT_CODE_KEY used by the deployed backend in a separate private mode-0600 file outside Git; never put the key value on the command line. Before proceeding, independently verify that all three point to the intended production release and that the deployed backend supports gift-code redemption. The `production` flag is an explicit operator guard; it does not establish that the selected table is the correct release table. Never commit, paste, print, email, or log the code file. Choose a private directory outside every Git checkout, with a path that does not already exist.

```sh
python3 scripts/issue_gift_codes.py create --file /private/path/gift-codes.txt --environment production --table RELEASE_TABLE --profile default --region RELEASE_REGION --key-file /private/path/gift-key.txt
python3 scripts/issue_gift_codes.py seed --file /private/path/gift-codes.txt --environment production --table RELEASE_TABLE --profile default --region RELEASE_REGION --key-file /private/path/gift-key.txt
```

The first command creates 100 unique codes in XXXX-XXXX format in a mode-0600 file without overwriting an existing file. Retain this file securely: it is the only plaintext record. The second conditionally writes all 100 HMAC-only rows in one DynamoDB transaction, then consistently reads back each exact available row. Its receipt prints a count only. The credentials need DynamoDB `TransactWriteItems` and consistent `GetItem` on the selected table.

If the seed command fails or times out, retain the same file and rerun the seed command with the same table, profile, and region. A fully matching inventory is accepted as the prior transaction; an empty inventory may be attempted again. A partial or changed inventory stops for investigation; do not generate replacement codes or distribute any until the complete inventory is verified. The resume check relies on the negligible chance that another issuance independently generated the same complete set. Do not redeem or distribute codes until the initial verification completes.
