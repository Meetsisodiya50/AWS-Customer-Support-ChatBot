#!/usr/bin/env python3
"""Generate BYOI data from isolated managed-harness sessions."""
import argparse
import hashlib
import json
from pathlib import Path
from harness_runtime import load_config, make_client, new_session, invoke, TOOL


def load_suite(path):
    tests = json.loads(Path(path).read_text(encoding='utf-8'))['tests']
    if not isinstance(tests, list) or not tests:
        raise ValueError('Nonempty tests list required')
    seen = set()
    for case in tests:
        for key in ('id','prompt','expected'):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f'Missing/invalid {key}')
        if case['id'] in seen: raise ValueError('Duplicate test ID')
        seen.add(case['id'])
        if case.get('expected_tool_calls', 0) not in (0,1): raise ValueError('Invalid expected tool count')
    return tests


SMOKE_IDS = ('faq_11', 'bug_25', 'bug_30', 'uncovered_32', 'other_36', 'other_40')


def smoke_cases(tests):
    by_id = {case["id"]: case for case in tests}
    return [by_id[test_id] for test_id in SMOKE_IDS]


def generate(tests, client, config, output, checks):
    failures = 0
    with Path(output).open('w', encoding='utf-8') as f, Path(checks).open('w', encoding='utf-8') as c:
        for case in tests:
            try:
                turn = invoke(client, config, new_session(), case['prompt'])
                response = turn.text
                tool_ok = turn.tool_calls == [TOOL] * case.get('expected_tool_calls', 0)
                ok = tool_ok
                calls = turn.tool_calls
            except Exception as exc:
                response = f'[HARNESS_ERROR] {type(exc).__name__}'
                ok, calls = False, []
            failures += not ok
            row = {'prompt':case['prompt'],'referenceResponse':case['expected'],
                   'modelResponses':[{'response':response,'modelIdentifier':'my-support-chatbot'}]}
            encoded = json.dumps(row, ensure_ascii=False)
            f.write(encoded + "\n")
            c.write(json.dumps({"id": case["id"], "tool_calls": calls, "passed": ok,
                                "record_sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest()}) + "\n")
            print(f"{case['id']}: wrote eval line; runtime/tool check {'PASS' if ok else 'FAIL'}")
    return failures


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tests-json', default='harness-tests.json')
    p.add_argument('--smoke', action='store_true', help='Run six representative cases')
    p.add_argument('--config', default='agentcore_config.json')
    p.add_argument('--out-jsonl', default='output_eval_dataset.jsonl')
    p.add_argument('--checks', default='runs/tool-checks.jsonl')
    a = p.parse_args()
    tests = load_suite(a.tests_json)
    if a.smoke:
        tests = smoke_cases(tests)
    if Path(a.out_jsonl).resolve() == Path(a.checks).resolve():
        p.error("Dataset and checks must be different files")
    config = load_config(a.config)
    Path(a.out_jsonl).parent.mkdir(parents=True, exist_ok=True)
    Path(a.checks).parent.mkdir(parents=True, exist_ok=True)
    return int(bool(generate(tests, make_client(config), config, a.out_jsonl, a.checks)))

if __name__ == '__main__': raise SystemExit(main())
