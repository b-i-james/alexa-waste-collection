# AWS setup for the widget test

Use the Alexa Developer Console for the initial visual and manual Data Store checks. The Lambda endpoint is required for touch completion. Perform the following steps as an AWS administrator or an authorized bootstrap role in **US East (N. Virginia)**. The dedicated IAM user can remain unprivileged when GitHub OIDC handles code updates.

## Bootstrap the development Lambda

1. Run `python3 scripts/package.py`. In CloudWatch Logs, create `/aws/lambda/alexa-waste-collection-widget-poc` with a 7-day retention period.
2. Create an IAM role for Lambda. Use the following trust policy and give the role only `logs:CreateLogStream` and `logs:PutLogEvents` on the specified log group's streams. Replace the example AWS account number with the actual one.

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Principal": {"Service": "lambda.amazonaws.com"},
       "Action": "sts:AssumeRole"
     }]
   }
   ```

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
       "Resource": "arn:aws:logs:us-east-1:123456789012:log-group:/aws/lambda/alexa-waste-collection-widget-poc:log-stream:*"
     }]
   }
   ```

3. Create the function `alexa-waste-collection-widget-poc` with Python 3.13, 128 MB, an 8-second timeout, and the execution role from step 2. Upload `dist/lambda.zip` and set the handler to `handler.lambda_handler`.
4. In Lambda's **Add trigger** menu, select **Alexa Skills Kit**, enable **Skill ID verification**, and enter the development skill's ID. In the Alexa Developer Console, set the skill's default endpoint to this Lambda ARN. [Amazon Lambda skill setup](https://developer.amazon.com/en-US/docs/alexa/custom-skills/host-a-custom-skill-as-an-aws-lambda-function.html)
5. Under the skill endpoint's **Alexa Skill Messaging** section, obtain the skill's client ID and secret. Set Lambda environment variables `ALEXA_SKILL_ID`, `ALEXA_CLIENT_ID`, and `ALEXA_CLIENT_SECRET` directly in AWS. The Lambda uses the skill's credentials for the `alexa::datastore` scope. Keep them outside the repository and avoid logging request bodies or environment configuration. [Data Store authentication](https://developer.amazon.com/en-US/docs/alexa/alexa-presentation-language/data-store-rest-api-reference.html#authentication)

If delegated instead of using an administrator, the bootstrap principal needs permission to create or configure the named Lambda, set its code and configuration, add the ASK permission, and pass only the named execution role to Lambda. An administrator can pre-create the role and log group to avoid issuing IAM role creation and logging setup permissions to that principal.

## Separate invocation boundaries before beta

The Alexa handler checks the skill ID but the skill ID is not a credential for direct Lambda invocation. Lambda resource and identity policies are the authorization boundary. Do not grant direct invoke access to the Alexa function to the test operator or Scheduler. The scheduler and operator must each use a separate Lambda function and execution role; event shape checks are defense in depth, not caller authentication. Restrict who can change code, configuration, resource policies, and assume these roles.

Provision the following in the same region and account, using the same `dist/lambda.zip`, Python runtime and memory as the Alexa function. Keep the operator timeout at 8 seconds and set the scheduler timeout to **45 seconds**. Its 55-second phase leases must outlast the function. If you set reserved concurrency on the scheduler Lambda, allow at least two concurrent invocations so delivery and calendar refresh can run independently. Create each named CloudWatch log group first with **7-day retention**; grant its execution role `logs:CreateLogStream` and `logs:PutLogEvents` only for that function's log streams, as in the example above. Scope DynamoDB access to the state table: Alexa and operator require `dynamodb:GetItem`, `dynamodb:PutItem`, and `dynamodb:UpdateItem`; scheduler also requires `dynamodb:Scan`. All three deliver Data Store updates and need the Alexa client credentials. If encrypted provider configuration is enabled, set its key ARN on Alexa and scheduler only; Alexa needs `kms:Encrypt`, scheduler needs `kms:Decrypt`, and operator needs no KMS permission or key ARN. Configure `WASTE_WIDGET_TEST_ENABLED=true` on both Alexa and operator functions only for the development test flow. Keep secrets out of the repository and logs.

| Function | Handler | Authorized invoker |
| --- | --- | --- |
| `alexa-waste-collection-widget-poc` | `handler.lambda_handler` | Alexa Skills Kit, restricted to the development skill ID |
| `alexa-waste-collection-widget-scheduler` | `handler.scheduler_handler` | Dedicated EventBridge Scheduler execution role |
| `alexa-waste-collection-widget-operator` | `handler.operator_handler` | Named developer/operator IAM principal only |

Grant `lambda:InvokeFunction` on the scheduler function ARN only to the dedicated Scheduler role; its trust policy must permit `scheduler.amazonaws.com` and constrain the source account and schedule group. Grant the operator principal `lambda:InvokeFunction` on the operator ARN only. Neither function should have an Alexa trigger, function URL, public resource policy, or broad cross-account invoke permission. Remove any existing developer or Scheduler access to invoke the Alexa function, including identity and resource policies, after the new paths are verified. Check for other inherited grants or explicit denies in all applicable IAM policies. The Scheduler role cannot invoke the operator function, and the operator cannot invoke the Alexa or Scheduler functions.

Roll out in this order, with both refresh schedules disabled during cutover:

1. Package the new code with `python3 scripts/package.py --us-pilot`; provision the two new functions and roles above, including environment settings, encryption access and 7-day log groups. Upload the package and set their handlers before directing any invocations to them.
2. Update the state stack's `SchedulerFunctionArn` parameter to the scheduler function ARN and `SchedulerRoleArn` to its restricted role, with `EnableRefresh=false`. The renamed parameter replaces `WidgetFunctionArn`; provide the new value explicitly when updating the stack. Confirm both disabled schedules target the scheduler ARN. The existing `refresh-widget` schedule sends `refresh-waste-reminders` for display delivery and cleanup. The new `refresh-calendars` schedule sends `refresh-waste-calendars` for external lookup.
3. Expand the code-update role to the three named functions as below. Run the deploy workflow after both new functions exist. It submits updates ending with Alexa and prints only the status and code checksum. Use an authorized AWS account to verify all three updates completed before re-enabling the schedule.
4. Verify Alexa interaction and the operator's `python3 scripts/widget_test.py status`, including that each principal is denied access to the other function ARNs. Enable both schedules, confirm a successful invocation for each action, and verify the existing Alexa widget continues to respond. Restrict legacy grants as above. The test command now targets the dedicated operator function; it will fail until provisioning and its IAM grant are complete.

For the optional KMS key, set `ProviderConfigRoleName` to the Alexa execution role and `SchedulerProviderConfigRoleName` to the scheduler execution role. The stack grants their respective key-scoped KMS actions above, constrained by `kms:EncryptionContext:application = alexa-waste-collection`. Check and remove any broader legacy grants. Never share the Scheduler invocation role as a Lambda execution role.

## Enable GitHub Actions OIDC

1. In GitHub, create the `widget-poc` environment and restrict deployment branches to **main**. Protect `main` with the Actions `test` check and an independent approving review. Apply the protections to administrators.
2. In AWS IAM, create or reuse the GitHub OIDC provider `https://token.actions.githubusercontent.com` with audience `sts.amazonaws.com`.
3. Create a deploy role with the trust and permissions below. Replace the AWS account placeholder. For forks, use the OIDC subject emitted by your repository. For the immutable format, replace both the GitHub names and their numeric owner and repository IDs. This role updates function code only. The workflow supplies no AWS access keys.

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Principal": {
         "Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
       },
       "Action": "sts:AssumeRoleWithWebIdentity",
       "Condition": {
         "StringEquals": {
           "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
           "token.actions.githubusercontent.com:sub": "repo:b-i-james@166948342/alexa-waste-collection@1491645493:environment:widget-poc"
         }
       }
     }]
   }
   ```

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Action": "lambda:UpdateFunctionCode",
       "Resource": [
       "arn:aws:lambda:us-east-1:123456789012:function:alexa-waste-collection-widget-poc",
       "arn:aws:lambda:us-east-1:123456789012:function:alexa-waste-collection-widget-scheduler",
       "arn:aws:lambda:us-east-1:123456789012:function:alexa-waste-collection-widget-operator"
     ]
     }]
   }
   ```

4. Set the GitHub environment variable `AWS_DEPLOY_ROLE_ARN` to the deployment role ARN. Run **Deploy proof-of-concept Lambda** from `main` after CI is green. The workflow submits a code update. Verify **Last update status** in the Lambda console before testing end to end. [GitHub AWS OIDC guide](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)

## Encrypted provider configuration

When packaging or importing the updated skill, set `WASTE_ALEXA_ENDPOINT_ARN` locally to the dedicated Alexa function ARN. The package puts that ARN in both the custom skill endpoint and the skill lifecycle event endpoint. Verify that a development skill disable event reaches the Alexa function before the beta. The Scheduler and test operator functions have separate handlers and never receive Alexa lifecycle events.

The state stack can optionally create a dedicated customer-managed KMS key and grant the separated Lambda roles access as described above. The conditional `ProviderConfigKeyArn` output supplies the key ARN for application configuration. The stack update principal needs permission to create the key and attach the inline role policy. The key is retained on stack deletion or replacement: preserve it while ciphertext exists, and plan key retirement separately.

Application wiring must instantiate `ProviderConfigCipher` with a KMS client and that ARN, encrypt provider lookup fields before storing them, and decrypt only when needed. Use the same stable household ID and non-sensitive provider ID on both calls. The KMS encryption context includes a SHA-256 hash of the household ID and the provider ID; KMS records encryption context in CloudTrail, so do not put addresses, credentials, or other sensitive values in either ID. KMS direct encryption accepts at most 4,096 bytes of serialized configuration. Existing plaintext profiles require an explicit migration before this protects them. KMS customer-managed keys and API calls incur charges; check current regional AWS KMS pricing before enabling this option.

## Verify development IAM and Echo cleanup before beta

Use a deployment administrator to read back all three Lambda handlers and execution roles, the Alexa trigger policy, both Scheduler targets and their role, and the effective IAM policies. From the operator profile, run `aws lambda invoke --profile Trashy --region us-east-1 --invocation-type DryRun --function-name FUNCTION /dev/null` for the three function names above. Require HTTP 204 for the operator and AccessDenied for Alexa and Scheduler. Dry runs do not execute skill code. Check the Scheduler role's effective invoke permissions against the same three resources and observe both scheduled actions after enabling them. Verify reminder delivery and cleanup continue while a slow test provider is stalled. Use an Alexa request from the development skill to verify the Alexa path.

Use a disposable Alexa account with a synthetic manual schedule, never a household whose data should be retained. Set up the development widget on a test Echo and confirm it shows that schedule. Use **Delete all Garbage Day data** and confirm the Echo enters setup and no longer shows the old schedule. Check DynamoDB for the erased marker and the absence of the prior profile, completion data, and delivery receipts. Repeat with a second test Echo offline, then reconnect it. Verify both displays exit the old schedule and that any pending cleanup record clears after successful delivery or expires after seven days. Record physical display results separately from Alexa Data Store API acceptance.
