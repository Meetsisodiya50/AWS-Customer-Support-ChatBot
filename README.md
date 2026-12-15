# AWS Customer Support Chatbot

[![CI](https://github.com/Meetsisodiya50/AWS-Customer-Support-ChatBot/actions/workflows/ci.yml/badge.svg)](https://github.com/Meetsisodiya50/AWS-Customer-Support-ChatBot/actions/workflows/ci.yml)

A customer support chatbot for a fictional online shop. It answers questions from a 32-entry FAQ, collects software bug reports over multiple turns, and creates tickets in DynamoDB. Requests outside its knowledge are redirected to human support.

The chatbot uses one Amazon Bedrock AgentCore managed harness with Amazon Nova Pro. Routing is handled by the system prompt rather than a separate classifier. Infrastructure is deployed with CloudFormation.

## Features

- Prompt-based routing across three customer support paths.
- Stateful, multi-turn bug report collection with required field validation.
- Automated ticket creation through AgentCore Gateway, Lambda and DynamoDB.
- FAQ-grounded answers and human support hand-off for unsupported requests.
- Infrastructure as code, automated regression tests and LLM-as-a-judge evaluation.

## Technology stack

| Component | Technology |
| --- | --- |
| Language | Python |
| Agent runtime | Amazon Bedrock AgentCore managed harness |
| Language model | Amazon Nova Pro (`us.amazon.nova-pro-v1:0`) |
| Tool integration | AgentCore Gateway (MCP) |
| Backend | AWS Lambda, Amazon DynamoDB |
| Infrastructure | AWS CloudFormation, IAM |
| Evaluation | Amazon Bedrock Evaluations, Amazon S3 |
| Automated checks | unittest, GitHub Actions |

## Architecture

```mermaid
flowchart TD
    U[Customer] --> C[Python chat client]
    C --> H[AgentCore managed harness]
    P[System prompt and FAQ] --> H
    H -->|Bug report| G[AgentCore Gateway]
    G --> L[Lambda]
    L --> D[(DynamoDB)]
    L -->|Ticket ID| H
    H -->|Platform question| F[FAQ answer]
    H -->|Unsupported request| S[Human support]
```

- **Bug reports:** collect the description, reproduction steps and environment before calling `bugreports___create_bug_report`. Return the actual ticket ID after a successful write.
- **Platform questions:** use the embedded FAQ for orders, shipping, returns, payments and other supported topics.
- **Other requests:** redirect unsupported or unrelated requests to a fictional demo support line.

## Getting started

Prerequisites: Python 3.10+, AWS CLI, an isolated AWS account or lab with AgentCore and Nova Pro access, and permissions to create the CloudFormation resources and invoke the services. Use `us-east-1`. AWS usage can incur charges; offline tests do not require an AWS account.

Clone this repository:

```bash
git clone https://github.com/Meetsisodiya50/AWS-Customer-Support-ChatBot.git aws-customer-support-chatbot
cd aws-customer-support-chatbot
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m unittest discover -s tests -v
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` instead of `source .venv/bin/activate`. The deployment and cleanup commands below use Bash syntax. If using Git Bash on Windows, activate the environment with `source .venv/Scripts/activate`.

### Deploy

Configure your AWS credentials through the AWS CLI credential chain, for example with `aws configure sso` if you use an AWS IAM Identity Center profile. If your lab provides temporary credentials, enter them in the current Bash session using the following commands (input is hidden):

```bash
read -rsp "AWS Access Key ID: " AWS_ACCESS_KEY_ID; echo; export AWS_ACCESS_KEY_ID
read -rsp "AWS Secret Access Key: " AWS_SECRET_ACCESS_KEY; echo; export AWS_SECRET_ACCESS_KEY
read -rsp "AWS Session Token: " AWS_SESSION_TOKEN; echo; export AWS_SESSION_TOKEN
```

Skip these three commands if you already have working AWS credentials. Do not store them in source files. Verify authentication before deploying:

```bash
export AWS_DEFAULT_REGION=us-east-1
export AWS_REGION=us-east-1
aws sts get-caller-identity --region us-east-1 >/dev/null
aws cloudformation deploy \
  --template-file cloudformation-tool.yaml \
  --stack-name bug-report-tool-stack \
  --capabilities CAPABILITY_NAMED_IAM \
  --region us-east-1
python setup_gateway.py
python create_harness.py
```

The tool stack creates the DynamoDB table, Lambda function and IAM roles. The Python setup scripts register the Gateway tool and create the harness. Resource IDs are discovered automatically and saved in `agentcore_config.json`, which is ignored by Git.

Use a fresh, dedicated project account/stack. Only the harness registered in the local config can be updated; if another harness has the same name, select a unique name using `--name`. If setup fails, inspect the AWS console and local config before retrying; partial resources may already exist. Do not delete the config before cleanup.

### Run the chatbot

```bash
python chat.py
```

Try this example conversation (illustrative inputs, not recorded model output):

```text
Checkout freezes.
Add an item to the cart, open checkout and click Pay.
Chrome on Windows 11.
```

The expected behavior is to ask for missing details, then call the tool and return the generated ticket ID after a successful write. Also try `What is your return policy?`, `Do you accept Bitcoin?` and `Tell me a joke.` in separate sessions. Type `quit` to exit. Each run starts a new session.

Verify the ticket in the database:

```bash
aws dynamodb scan --table-name bug-report-tool-stack-bug-reports --region us-east-1
```

To change the chatbot's behavior, edit `system_prompt.txt` and run `python create_harness.py` again. Keep the `{{FAQ}}` placeholder exactly once; the setup script inserts `online_shop_faq.md` automatically.

## Testing and evaluation

Local unit tests cover Lambda validation, database failures, prompt construction, session IDs, stream parsing, Gateway retry tokens and evaluation data generation. GitHub Actions runs the tests, dependency compatibility checks, Python compilation and a dependency vulnerability audit on pushes and pull requests, using Python 3.10 and 3.12.

The cloud test suite contains 43 single-turn cases, including FAQ grounding, incomplete bug reports, unsupported requests and prompt injection attempts. Each case gets its own session. Start with the six-case smoke subset before running all cases. These commands invoke AWS and may create synthetic tickets; use a dedicated table with no concurrent writers.

```bash
python generate-eval-dataset.py --smoke --out-jsonl runs/smoke.jsonl --checks runs/smoke-checks.jsonl
python check_harness.py --allow-writes
python generate-eval-dataset.py
python evaluate.py
```

`check_harness.py` checks multi-turn tool calls, database fields, premature and duplicate writes, and session isolation. `generate-eval-dataset.py` writes precomputed responses and separate runtime/tool checks. `evaluate.py` validates the dataset locally; it does not submit a job unless `--submit` is specified. Do not proceed with failed checks.

To run the Bedrock LLM-as-a-judge correctness evaluation:

```bash
aws cloudformation deploy \
  --template-file cloudformation-testing.yaml \
  --stack-name bug-report-testing-stack \
  --capabilities CAPABILITY_NAMED_IAM \
  --region us-east-1
python evaluate.py --submit
```

The script uploads the JSONL dataset to S3 and submits a BYOI evaluation using `Builtin.Correctness` and Nova Pro as the judge. Open Amazon Bedrock → Evaluations in the AWS console to inspect the completed job. Save actual per-record scores, run date, model and observations before cleanup. Runtime/tool checks are not a substitute for semantic correctness scores.

| Validation | Status |
| --- | --- |
| Automated regression tests | 33/33 passed |
| Python compatibility | Python 3.10 and 3.12 (CI) |
| GitHub Actions CI | Passing |
| AWS SDK | Boto3 and Botocore (pinned in requirements.txt) |
| Dependency compatibility | Passed |
| Dependency security audit | Passed on the verified CI run (`urllib3==2.8.0`) |
| Live smoke evaluation | 6 cases prepared; execution pending |
| Live single-turn evaluation | 43 cases prepared; execution pending |
| Live multi-turn integration checks | Prepared; execution pending |
| Bedrock correctness | Current-version evaluation pending |

The offline checks validate code behavior using synthetic inputs and mocked AWS services. They do not establish live routing accuracy, FAQ faithfulness or successful AWS deployment. See the [CI workflow](https://github.com/Meetsisodiya50/AWS-Customer-Support-ChatBot/actions/workflows/ci.yml) for the current build status.

### Dependency maintenance

- Dependencies are pinned in `requirements.txt` for reproducible installations.
- Dependabot checks Python dependencies and GitHub Actions updates weekly.
- Related AWS SDK dependencies are grouped to maintain compatibility.
- Incompatible dependency versions are excluded from automated update proposals.
- The `main` branch is protected by required CI checks before merging.

See [evaluation-results.md](evaluation-results.md) for detailed testing and evaluation results.

## Implementation screenshots

The screenshots below document the earlier Bedrock Flows and AgentCore integration implementation. They illustrate the original deployment, response behavior, ticket persistence and evaluation workflow; they are not live validation of the unified harness described above.

### Architecture and deployment

![Original Bedrock Flow architecture](screenshots/bedrock_full_flow_diagram.png)

<details>
<summary>CloudFormation deployment and Lambda test</summary>

![CloudFormation stack](screenshots/CloudFormation-stack-info.png)

![Lambda test response](screenshots/01-lambda-test-success.png)

</details>

### Customer support routing

<details>
<summary>Covered FAQ, uncovered FAQ and other requests</summary>

#### FAQ-grounded response

![Covered FAQ](screenshots/03-faq-covered-test.png)

#### Unsupported platform question

![Uncovered FAQ](screenshots/04-faq-uncovered-test.png)

#### Other request

![Human support hand-off](screenshots/05-other-request-test.png)

</details>

### Bug ticket creation and persistence

<details>
<summary>Incomplete bug report handling (earlier implementation)</summary>

![Incomplete bug report](screenshots/06-bug-incomplete-details-test.png)

</details>

![AgentCore bug report](screenshots/agentcore_bug_report_success.png)

![DynamoDB ticket persistence](screenshots/dynamodb_bug_report_persistence.png)

### Evaluation evidence

![AgentCore integration checks](screenshots/agentcore_harness_evaluation_success.png)

![Bedrock Flow correctness evaluation](screenshots/bedrock_evaluation_correctness_1.png)

## Project files

| File | Purpose |
| --- | --- |
| `chat.py`, `harness_runtime.py` | Chat interface and shared AgentCore client |
| `system_prompt.txt`, `online_shop_faq.md` | Routing rules and shop knowledge |
| `setup_gateway.py`, `create_harness.py` | AgentCore setup |
| `create_bug_report.py`, `cloudformation-tool.yaml` | Ticket tool and AWS infrastructure |
| `harness-tests.json`, `generate-eval-dataset.py` | Test cases and response dataset generation |
| `check_harness.py`, `evaluate.py` | Live integration checks and Bedrock judge |
| `cloudformation-testing.yaml` | S3 and evaluation IAM role |
| `tests/`, `.github/workflows/` | Offline regression tests and CI |
| `.github/dependabot.yml` | Automated dependency maintenance |
| `evaluation-results.md` | Testing results and evaluation observations |
| `requirements.txt` | Pinned Python dependencies |
| `cleanup_agentcore.py` | AgentCore resource teardown |
| `screenshots/` | Implementation and evaluation evidence |

## Cleanup

Save evidence before deleting resources. Only run cleanup on the dedicated project account and resources you created.

```bash
python cleanup_agentcore.py
```

If the evaluation stack was deployed, retrieve its bucket name and verify that it contains only disposable project artifacts before running the deletion commands:

```bash
BUCKET=$(aws cloudformation describe-stacks --stack-name bug-report-testing-stack \
  --query "Stacks[0].Outputs[?OutputKey=='EvalDatasetBucketName'].OutputValue | [0]" \
  --output text --region us-east-1)
printf 'Project bucket: %s\n' "$BUCKET"
# After checking the bucket and saving results:
aws s3 rm "s3://$BUCKET" --recursive --region us-east-1
aws cloudformation delete-stack --stack-name bug-report-testing-stack --region us-east-1
aws cloudformation wait stack-delete-complete --stack-name bug-report-testing-stack --region us-east-1
```

Delete the tool stack after AgentCore cleanup (this also deletes the ticket table):

```bash
aws cloudformation delete-stack --stack-name bug-report-tool-stack --region us-east-1
aws cloudformation wait stack-delete-complete --stack-name bug-report-tool-stack --region us-east-1
```

Confirm deletion in the AWS console and review residual project log groups and billing. Keep the config until deletion is verified, then archive privately or remove it before redeploying.

## Limitations

This is a demonstration project, not a production customer support system. Use synthetic data only. The phone number is fictional. Prompt injection defenses and duplicate prevention are best effort; conditional writes prevent UUID collisions, not repeated logical reports. The IAM template includes broad harness permissions that should be tightened before real deployment. No public authentication, rate limiting or production guardrail is configured. Do not publish credentials, raw logs, AWS resource IDs or actual customer data.

## License

See [LICENSE](LICENSE) for copyright and permission notices. The implementation includes existing licensed components and starter code; their original notices and applicable redistribution terms remain in effect.
