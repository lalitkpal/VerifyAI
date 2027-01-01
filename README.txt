VerifyAI
========

VerifyAI checks how an AI agent completes a task and evaluates the answer
it returns. Use it to test a tool sequence, compare releases, review
sensitive data handling, or investigate a failed workflow.

Choose a starting point

  Recorded tool calls     Run the offline example below.
  Prompts and responses   Start the local dashboard on port 8000.
  Shared agent testing    Start the authenticated agent service on port 8080.

Run your first check
--------------------

From the repository root, create a Python 3.11 environment.

    python3.11 -m venv .venv
    source .venv/bin/activate
    python -m pip install click pyyaml httpx pydantic==1.10.21 jsonschema

On Windows, use py -3.11 -m venv .venv and activate the environment with
.venv\Scripts\Activate.ps1 in PowerShell.

Check whether an agent looked up a record before updating its draft.

    python -m verifyai.cli.main trajectory --policy examples/policy.json examples/calls.json

The expected result is "passed" with two calls, zero errors and no
violations. The policy allows one update attempt and requires draft=true.
To test the failure path, make a copy of examples/calls.json, set draft
to false and pass the copy to the command. The argument_mismatch violation
points to index 1, the second call. Neither example performs a real update.

Use your own recordings
-----------------------

1. Copy examples/policy.json and specify allowed tools, argument constraints,
   call limits and the required sequence.
2. Capture every attempt, including failures and retries, in execution
   order. Use unique call IDs and remove unrelated sensitive data.
3. Replace the example paths with your policy and recording. Keep the
   approved policy independent of the agent under test.
4. Inspect violations and remaining steps. Compare repeated runs against
   a baseline before releasing a change.

    python -m verifyai.cli.main benchmark --policy examples/benchmark-policy.json --baseline examples/baseline.json examples/runs.json

The example compares two ticket resolutions. Both pass, with a mean
latency of 250 ms and a total recorded cost of $0.003.

Other offline checks
--------------------

Replay a scripted workflow with mock tools.

    python -m verifyai.cli.main simulate examples/scenario.json

Review agent handoffs, delegated permissions and memory ownership.

    python -m verifyai.cli.main assurance examples/assurance.json

Check a security policy and inspect ten variations of the recording.

    python -m verifyai.cli.main security examples/security.json --exercise

Assess privacy controls and review evidence for a release.

    python -m verifyai.cli.main privacy assess examples/privacy.json
    python -m verifyai.cli.main governance examples/governance.json

Exit 0 means the automated check passed. Exit 1 indicates a failed gate.
Exit 2 indicates an input, usage or request error. Privacy, governance
and monitoring can return 3 for incomplete evidence or further review.
The governance example deliberately returns 3 for human review.

Local dashboard
---------------

Use this service for response evaluation, code checks, retrieval quality,
judge rubrics and prompt regression tests. Install the full dependencies
in your activated environment.

    python -m pip install -r requirements.txt click pyyaml
    python -m spacy download en_core_web_lg
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

Open http://127.0.0.1:8000 or visit http://127.0.0.1:8000/docs for the API.
The server creates verifyai.db in its working directory. Some evaluators
download models on first use. Configure VERIFYAI_SECRET_KEY_FILE before
saving provider credentials. Keep this local deployment private.

Run a response suite from a second terminal with the environment active.

    python -m verifyai.cli.main run --config example_test_suite.yaml --fail-under 85

Review individual safety gates and score thresholds as well as the overall
pass rate. A failed safety gate can block a release even at a high pass rate.

Agent service
-------------

For a new installation with Docker Compose, provision accounts from an
interactive terminal. Save the tokens securely. Skip the first command
if accounts.json already exists.

    python -m verifyai.provision demo
    docker compose up --build -d

Sign in with an operator token to start. Use a separate auditor for reviews.

    http://127.0.0.1:8080/security     Tool permissions and session reviews
    http://127.0.0.1:8080/privacy      Consent, deletion and data transfers
    http://127.0.0.1:8080/governance   Component and decision assessments
    http://127.0.0.1:8080/operations   Drift, risk and release monitoring

Start with synthetic records. Recorded checks depend on complete evidence.
A trusted executor must enforce runtime decisions. Regulatory assessment
results require qualified review and do not establish legal compliance.

Further reading
---------------

    README.md               GitHub overview and example links
    docs/VERIFICATION.md    Policy options, response checks and API routes
    AGENT_SERVICE.md        SDK integrations, OpenTelemetry and workers
    docs/OPERATIONS.txt     Deployment, security, privacy and governance
    examples/               Sample policies, recordings and evidence
