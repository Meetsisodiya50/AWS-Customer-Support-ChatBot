import importlib.util
import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TicketTests(unittest.TestCase):
    def setUp(self):
        self.table = Mock()
        with patch.dict(os.environ, {'TABLE_NAME': 'test-table'}), patch('boto3.resource') as resource:
            resource.return_value.Table.return_value = self.table
            self.tool = load('ticket_tool', 'create_bug_report.py')
        self.event = {'description': 'Checkout freezes', 'stepsToReproduce': 'Click Pay', 'environment': 'Chrome on Linux'}

    def test_gateway_success(self):
        result = self.tool.lambda_handler(self.event, None)
        self.assertEqual(result['status'], 'OPEN')
        item = self.table.put_item.call_args.kwargs['Item']
        self.assertEqual(item['ticketId'], result['ticketId'])
        for key, value in self.event.items():
            self.assertEqual(item[key], value)
        self.assertEqual(item['status'], 'OPEN')
        self.assertIn('createdAt', item)
        self.table.put_item.assert_called_once()

    def test_missing_fields(self):
        for key in self.event:
            with self.subTest(key=key):
                event = dict(self.event); del event[key]
                self.assertIn(key, self.tool.lambda_handler(event, None)['missingFields'])
        self.table.put_item.assert_not_called()

    def test_whitespace(self):
        self.assertIn('error', self.tool.lambda_handler(dict(self.event, environment='   '), None))
        self.table.put_item.assert_not_called()

    def test_non_string(self):
        for value in [42, [], {}, True, None]:
            with self.subTest(value=value):
                self.assertIn('error', self.tool.lambda_handler(dict(self.event, environment=value), None))
        self.table.put_item.assert_not_called()

    def test_bad_event(self):
        self.assertEqual(self.tool.lambda_handler([], None)['error'], 'invalid_request')
        self.table.put_item.assert_not_called()

    def test_wrong_tool(self):
        context = SimpleNamespace(client_context=SimpleNamespace(custom={'bedrockAgentCoreToolName':'bugreports___wrong'}))
        self.assertEqual(self.tool.lambda_handler(self.event, context)['error'], 'unsupported_tool')
        self.table.put_item.assert_not_called()

    def test_correct_namespaced_tool(self):
        context = SimpleNamespace(client_context=SimpleNamespace(custom={'bedrockAgentCoreToolName':'bugreports___create_bug_report'}))
        self.assertEqual(self.tool.lambda_handler(self.event, context)['status'], 'OPEN')

    def test_classic_contract(self):
        event = {'messageVersion':'1.0', 'actionGroup':'report', 'function':'create_bug_report', 'parameters':[{'name':k,'value':v} for k,v in self.event.items()]}
        result = self.tool.lambda_handler(event, None)
        payload = json.loads(result['response']['functionResponse']['responseBody']['TEXT']['body'])
        self.assertEqual(payload['status'], 'OPEN')
        self.table.put_item.assert_called_once()

    def test_storage_failure(self):
        self.table.put_item.side_effect = ClientError({'Error':{'Code':'AccessDeniedException','Message':'denied'}}, 'PutItem')
        result = self.tool.lambda_handler(self.event, None)
        self.assertEqual(result['error'], 'storage_failed')
        self.assertNotIn('ticketId', result)

    def test_length_limit(self):
        self.assertEqual(self.tool.lambda_handler(dict(self.event, description='x'*4001), None)['error'], 'field_too_long')
        self.table.put_item.assert_not_called()

    def test_inline_matches_source(self):
        template = (ROOT/'cloudformation-tool.yaml').read_text()
        code = template.split('        ZipFile: |\n',1)[1].split('\n  # The AgentCore Gateway',1)[0]
        self.assertEqual(textwrap.dedent(code).strip(), (ROOT/'create_bug_report.py').read_text().strip())


class HarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import harness_runtime, create_harness
        cls.runtime=harness_runtime; cls.harness=create_harness
        cls.eval=load('eval_runner','generate-eval-dataset.py'); cls.judge=load('judge_runner','evaluate.py')
        cls.config={'harness_arn':'example','gateway_arn':'example','region':'us-east-1'}

    def event(self, text='Answer'):
        return [{'contentBlockDelta':{'delta':{'text':text}}},{'messageStop':{'stopReason':'end_turn'}}]

    def test_prompt_insertion(self):
        prompt=self.harness.load_prompt(ROOT/'system_prompt.txt',ROOT/'online_shop_faq.md')
        self.assertNotIn('{{FAQ}}',prompt); self.assertIn('30 days',prompt); self.assertIn('bugreports___create_bug_report',prompt)

    def test_missing_placeholder(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'prompt'; p.write_text('No FAQ')
            with self.assertRaises(ValueError): self.harness.load_prompt(p,ROOT/'online_shop_faq.md')

    def test_duplicate_placeholder(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'prompt'; p.write_text('{{FAQ}} {{FAQ}}')
            with self.assertRaises(ValueError): self.harness.load_prompt(p,ROOT/'online_shop_faq.md')

    def test_stream_success(self):
        client=Mock(); client.invoke_harness.return_value={'stream':self.event()}
        self.assertEqual(self.runtime.invoke(client,self.config,'session','hello').text,'Answer')
        self.assertEqual(client.invoke_harness.call_args.kwargs['model']['bedrockModelConfig']['modelId'],self.runtime.MODEL)

    def test_stream_tool(self):
        client=Mock(); client.invoke_harness.return_value={'stream':[{'contentBlockStart':{'start':{'toolUse':{'name':self.runtime.TOOL}}}},{'messageStop':{'stopReason':'tool_use'}},*self.event('Ticket open')]}
        self.assertEqual(self.runtime.invoke(client,self.config,'session','bug').tool_calls,[self.runtime.TOOL])

    def test_stream_errors(self):
        client=Mock(); client.invoke_harness.return_value={'stream':[{'internalServerException':{}}]}
        with self.assertRaises(RuntimeError): self.runtime.invoke(client,self.config,'session','hello')

    def test_stream_empty(self):
        client=Mock(); client.invoke_harness.return_value={'stream':self.event('')}
        with self.assertRaises(RuntimeError): self.runtime.invoke(client,self.config,'session','hello')

    def test_stream_truncated(self):
        client=Mock(); client.invoke_harness.return_value={'stream':[{'contentBlockDelta':{'delta':{'text':'Partial'}}}]}
        with self.assertRaises(RuntimeError): self.runtime.invoke(client,self.config,'session','hello')

    def test_stream_bad_stop(self):
        client=Mock(); client.invoke_harness.return_value={'stream':[{'contentBlockDelta':{'delta':{'text':'Partial'}}},{'messageStop':{'stopReason':'max_tokens'}}]}
        with self.assertRaises(RuntimeError): self.runtime.invoke(client,self.config,'session','hello')

    def test_session_ids(self):
        ids={self.runtime.new_session() for _ in range(100)}; self.assertEqual(len(ids),100); self.assertTrue(all(len(x)>=33 for x in ids))

    def test_suite(self):
        cases=self.eval.load_suite(ROOT/'harness-tests.json'); self.assertEqual(len(cases),43); self.assertEqual(sum(x['expected_tool_calls'] for x in cases),2)

    def test_smoke_suite(self):
        cases = self.eval.smoke_cases(self.eval.load_suite(ROOT/'harness-tests.json'))
        self.assertEqual(len(cases), 6)
        self.assertEqual(sum(x['expected_tool_calls'] for x in cases), 1)
        self.assertEqual(len({x['id'] for x in cases}), 6)

    def test_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'tests'; case={'id':'a','prompt':'x','expected':'y'}; p.write_text(json.dumps({'tests':[case,case]}))
            with self.assertRaises(ValueError): self.eval.load_suite(p)

    def test_generate_isolated_sessions(self):
        client=Mock(); client.invoke_harness.return_value={'stream':self.event()}; cases=[{'id':str(i),'prompt':'x','expected':'y'} for i in range(2)]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'out'; c=Path(d)/'checks'; self.assertEqual(self.eval.generate(cases,client,self.config,p,c),0); self.assertEqual(len(self.judge.validate_dataset(p)),2)
        ids=[x.kwargs['runtimeSessionId'] for x in client.invoke_harness.call_args_list]; self.assertEqual(len(set(ids)),2)

    def test_checks_bound_to_dataset(self):
        client = Mock()
        client.invoke_harness.return_value = {'stream': self.event()}
        cases = [{'id': 'case1', 'prompt': 'x', 'expected': 'y'}]
        with tempfile.TemporaryDirectory() as d:
            dataset, checks = Path(d)/'dataset', Path(d)/'checks'
            self.eval.generate(cases, client, self.config, dataset, checks)
            self.assertEqual(len(self.judge.validate_checks(dataset, checks)), 1)
            row = json.loads(dataset.read_text())
            row['prompt'] = 'different prompt'
            dataset.write_text(json.dumps(row) + '\n')
            with self.assertRaises(ValueError):
                self.judge.validate_checks(dataset, checks)

    def test_checks_reject_failed_or_missing_records(self):
        with tempfile.TemporaryDirectory() as d:
            dataset, checks = Path(d)/'dataset', Path(d)/'checks'
            dataset.write_text('{}\n')
            checks.write_text('')
            with self.assertRaises(ValueError):
                self.judge.validate_checks(dataset, checks)
            checks.write_text(json.dumps({'id': 'x', 'passed': False}) + '\n')
            with self.assertRaises(ValueError):
                self.judge.validate_checks(dataset, checks)

    def test_generate_errors_rejected(self):
        client=Mock(); client.invoke_harness.side_effect=RuntimeError('private detail'); cases=[{'id':'x','prompt':'x','expected':'y'}]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'out'; c=Path(d)/'checks'; self.assertEqual(self.eval.generate(cases,client,self.config,p,c),1)
            self.assertNotIn('private detail',p.read_text())
            with self.assertRaises(ValueError): self.judge.validate_dataset(p)

    def test_generate_unexpected_tool(self):
        client=Mock(); client.invoke_harness.return_value={'stream':[{'contentBlockStart':{'start':{'toolUse':{'name':self.runtime.TOOL}}}},*self.event()]}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.eval.generate([{'id':'x','prompt':'x','expected':'y'}],client,self.config,Path(d)/'out',Path(d)/'checks'),1)

    def test_sdk_model_shape(self):
        from botocore.session import Session
        from botocore.validate import validate_parameters
        shape=Session().get_service_model('bedrock-agentcore').operation_model('InvokeHarness').input_shape
        client=Mock(); client.invoke_harness.return_value={'stream':self.event()}; self.runtime.invoke(client,self.config,self.runtime.new_session(),'hello')
        validate_parameters(client.invoke_harness.call_args.kwargs,shape)

class GatewayTests(unittest.TestCase):
    def test_retry_reuses_client_token(self):
        import setup_gateway
        operation = Mock(side_effect=[RuntimeError('temporary error'), {'gatewayId': 'demo'}])
        with patch('setup_gateway.time.sleep'):
            result = setup_gateway.create_with_retry(operation, 'create_gateway')
        self.assertEqual(result['gatewayId'], 'demo')
        first, second = operation.call_args_list
        self.assertEqual(first.kwargs['clientToken'], second.kwargs['clientToken'])

    def test_explicit_token_preserved(self):
        import setup_gateway
        operation = Mock(return_value={'targetId': 'demo'})
        setup_gateway.create_with_retry(operation, 'create_gateway_target', clientToken='existing-token')
        self.assertEqual(operation.call_args.kwargs['clientToken'], 'existing-token')

    def test_distinct_creates_have_distinct_tokens(self):
        import setup_gateway
        operation = Mock(return_value={})
        setup_gateway.create_with_retry(operation, 'create_gateway')
        setup_gateway.create_with_retry(operation, 'create_gateway')
        first, second = operation.call_args_list
        self.assertNotEqual(first.kwargs['clientToken'], second.kwargs['clientToken'])


if __name__=='__main__': unittest.main()
