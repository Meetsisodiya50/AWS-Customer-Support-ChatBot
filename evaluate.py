#!/usr/bin/env python3
"""Submit a BYOI correctness job only after valid harness responses exist."""
import argparse
import hashlib
import json
import uuid
from pathlib import Path
import boto3
from botocore.config import Config

def validate_dataset(path):
    records=[json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not records: raise ValueError('Empty dataset')
    for row in records:
        r=row['modelResponses'][0]
        if not r['response'].strip() or '[HARNESS_ERROR]' in r['response'] or r['modelIdentifier']!='my-support-chatbot':
            raise ValueError('Dataset contains failed/empty responses or wrong model identifier')
        if not row['prompt'].strip() or not row['referenceResponse'].strip(): raise ValueError('Empty prompt/reference')
    return records

def validate_checks(dataset_path, checks_path):
    """Reject stale, reordered, incomplete, or failed runtime checks."""
    lines = [line for line in Path(dataset_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    checks = [json.loads(line) for line in Path(checks_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(lines) != len(checks):
        raise ValueError("Dataset/check count mismatch")
    seen = set()
    for line, check in zip(lines, checks):
        if check.get("passed") is not True or check.get("record_sha256") != hashlib.sha256(line.encode("utf-8")).hexdigest():
            raise ValueError("Runtime/tool checks failed or do not match the dataset")
        test_id = check.get("id")
        if not isinstance(test_id, str) or not test_id or test_id in seen:
            raise ValueError("Invalid or duplicate check ID")
        seen.add(test_id)
    return checks


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--dataset',default='output_eval_dataset.jsonl'); p.add_argument('--submit',action='store_true'); p.add_argument('--checks',default='runs/tool-checks.jsonl'); a=p.parse_args()
    records=validate_dataset(a.dataset)
    validate_checks(a.dataset, a.checks)
    print(f'{len(records)} valid records and runtime/tool checks')
    if not a.submit: return
    region='us-east-1'; cf=boto3.client('cloudformation',region_name=region)
    outputs={x['OutputKey']:x['OutputValue'] for x in cf.describe_stacks(StackName='bug-report-testing-stack')['Stacks'][0]['Outputs']}
    bucket=outputs['EvalDatasetBucketName']; run=uuid.uuid4().hex[:12]; key=f'datasets/{run}.jsonl'; uri=f's3://{bucket}/{key}'
    boto3.client('s3',region_name=region).upload_file(a.dataset,bucket,key)
    bedrock=boto3.client('bedrock',region_name=region,config=Config(retries={'total_max_attempts':1}))
    result=bedrock.create_evaluation_job(jobName=f'support-chatbot-{run}',roleArn=outputs['BedrockEvalRoleArn'],evaluationConfig={'automated':{'datasetMetricConfigs':[{'taskType':'General','dataset':{'name':'support-chatbot','datasetLocation':{'s3Uri':uri}},'metricNames':['Builtin.Correctness']}],'evaluatorModelConfig':{'bedrockEvaluatorModels':[{'modelIdentifier':'amazon.nova-pro-v1:0'}]}}},inferenceConfig={'models':[{'precomputedInferenceSource':{'inferenceSourceIdentifier':'my-support-chatbot'}}]},outputDataConfig={'s3Uri':f's3://{bucket}/results/{run}/'})
    Path('runs').mkdir(exist_ok=True); Path('runs/evaluation-job.json').write_text(json.dumps(result,default=str,indent=2)); print('Evaluation submitted; inspect status in the Bedrock console. Save actual per-record scores before cleanup.')

if __name__=='__main__': main()
