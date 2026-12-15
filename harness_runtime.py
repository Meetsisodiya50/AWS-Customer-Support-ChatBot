"""Shared managed-harness client; no local routing or agent loop."""
import json
import uuid
from pathlib import Path
from dataclasses import dataclass
import boto3
from botocore.config import Config
from create_harness import model_config

MODEL = 'us.amazon.nova-pro-v1:0'
TOOL = 'bugreports___create_bug_report'

@dataclass
class Turn:
    text: str
    tool_calls: list


def load_config(path='agentcore_config.json'):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    for key in ('harness_arn', 'gateway_arn', 'region'):
        if not config.get(key):
            raise ValueError(f'Missing {key}; complete gateway and harness setup')
    if config['region'] != 'us-east-1' or config.get('model_id', MODEL) != MODEL:
        raise ValueError('This project requires us-east-1 and Nova Pro')
    return config


def new_session():
    return f'{uuid.uuid4()}-support-chat'


def make_client(config):
    return boto3.client('bedrock-agentcore', region_name=config['region'],
                        config=Config(read_timeout=300, retries={'total_max_attempts': 1}))


def invoke(client, config, session, prompt):
    response = client.invoke_harness(harnessArn=config['harness_arn'], runtimeSessionId=session,
        model=model_config(MODEL), tools=[{'type':'agentcore_gateway','name':'support_gateway',
        'config':{'agentCoreGateway':{'gatewayArn':config['gateway_arn']}}}],
        messages=[{'role':'user','content':[{'text':prompt}]}])
    stream = response.get('stream')
    if stream is None:
        raise RuntimeError('Missing harness event stream')
    messages, buffer, calls = [], [], []
    final_stop = None
    try:
        for event in stream:
            if any(k.lower().endswith(('exception','error')) for k in event):
                raise RuntimeError('Harness stream returned an error event')
            tool = event.get('contentBlockStart', {}).get('start', {}).get('toolUse')
            if tool:
                calls.append(tool.get('name', 'unknown'))
            text = event.get('contentBlockDelta', {}).get('delta', {}).get('text')
            if text:
                buffer.append(text)
            if 'messageStop' in event:
                final_stop = event['messageStop'].get('stopReason')
                messages.append(''.join(buffer)); buffer = []
    finally:
        if hasattr(stream, 'close'):
            stream.close()
    if buffer or not messages or not messages[-1].strip() or final_stop != 'end_turn':
        raise RuntimeError(f'Incomplete or empty harness response (stop={final_stop})')
    return Turn(messages[-1], calls)
