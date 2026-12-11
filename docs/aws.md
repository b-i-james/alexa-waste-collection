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

## Enable GitHub Actions OIDC

1. In GitHub, create the `widget-poc` environment and restrict deployment branches to **main**.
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
       "Resource": "arn:aws:lambda:us-east-1:123456789012:function:alexa-waste-collection-widget-poc"
     }]
   }
   ```

4. Set the GitHub environment variable `AWS_DEPLOY_ROLE_ARN` to the deployment role ARN. Run **Deploy proof-of-concept Lambda** from `main` after CI is green. The workflow submits a code update. Verify **Last update status** in the Lambda console before testing end to end. [GitHub AWS OIDC guide](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)

## Encrypted provider configuration

The state stack can optionally create a dedicated customer-managed KMS key and grant an existing Lambda execution role `kms:Encrypt` and `kms:Decrypt` on that key. Set `ProviderConfigRoleName` to the role's name when updating the stack; its default empty value leaves existing deployments unchanged. The conditional `ProviderConfigKeyArn` output supplies the key ARN for application configuration. The stack update principal needs permission to create the key and attach the inline role policy. The key is retained on stack deletion or replacement: preserve it while ciphertext exists, and plan key retirement separately.

Application wiring must instantiate `ProviderConfigCipher` with a KMS client and that ARN, encrypt provider lookup fields before storing them, and decrypt only when needed. Use the same stable household ID and non-sensitive provider ID on both calls. The KMS encryption context includes a SHA-256 hash of the household ID and the provider ID; KMS records encryption context in CloudTrail, so do not put addresses, credentials, or other sensitive values in either ID. KMS direct encryption accepts at most 4,096 bytes of serialized configuration. Existing plaintext profiles require an explicit migration before this protects them. KMS customer-managed keys and API calls incur charges; check current regional AWS KMS pricing before enabling this option.
