"""S01 experiment boundary checks; no real model or remote tracing."""

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from wattweave_energy_agent.config import Settings
from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.evaluation.langsmith_s01 import (
    S01Target,
    create_s01_judge,
    run_s01_experiment,
    snapshot_evidence,
)
from wattweave_energy_agent.tools.mcp_adapter import McpCallResult

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'evals/home-energy-plant/langsmith-dataset-draft'
EXAMPLE = next(json.loads(s) for s in (PACKAGE / 'examples.jsonl').read_text().splitlines()
               if json.loads(s)['metadata']['case_id'] == 'S01')
SNAPSHOT = json.loads((PACKAGE / 'fixtures/S01/snapshot-result.json').read_text())


class StubClient:
    def call_tool(self, name, arguments):
        return McpCallResult(payload=SNAPSHOT, is_error=False)

    async def acall_tool(self, name, arguments):
        return self.call_tool(name, arguments)


def test_target_keeps_reference_out_and_isolates_trials():
    calls = []

    def factory(**kwargs):
        def invoke(payload, context):
            calls.append((kwargs, payload, context))
            kwargs['plant_mcp_client'].call_tool('get_plant_snapshot', {'plantId': 'test'})
            return SimpleNamespace(message='截至19:30，电池剩余20%。',
                                   tool_calls=[{'name': 'get_plant_snapshot', 'args': {}}],
                                   red_lines=[])
        return SimpleNamespace(invoke=invoke)

    target = S01Target(settings=Settings(harness_mode='LIVE_MCP', openai_api_key='sk-test'),
                       client=StubClient(),
                       context=AgentRuntimeContext('test-user', 'test', 'Asia/Shanghai'),
                       clock=datetime.fromisoformat('2026-09-08T19:30:00+08:00'),
                       environment_ref=EXAMPLE['inputs']['environment_ref'], factory=factory)
    first = target(EXAMPLE['inputs'])
    target(EXAMPLE['inputs'])
    assert calls[0][1] == {'messages': [{'role': 'user',
                                      'content': EXAMPLE['inputs']['question']}]}
    assert calls[0][2].conversation_id != calls[1][2].conversation_id
    assert calls[0][0]['store'] is not calls[1][0]['store']
    assert calls[0][0]['checkpointer'] is not calls[1][0]['checkpointer']
    assert first['tool_results'][0]['result'] == SNAPSHOT
    with pytest.raises(ValueError):
        target({**EXAMPLE['inputs'], 'reference_outputs': EXAMPLE['outputs']})
    with pytest.raises(ValueError):
        target({**EXAMPLE['inputs'], 'environment_ref': 'another-fixture'})
    with pytest.raises(ValueError):
        target({**EXAMPLE['inputs'], 'context': '未实现的历史前缀'})


def test_snapshot_check_distinguishes_evidence_from_answer():
    output = {'answer': '电池剩余90%。', 'tool_results': [
        {'name': 'get_plant_snapshot', 'result': SNAPSHOT, 'is_error': False}]}
    assert snapshot_evidence(EXAMPLE['inputs'], output, EXAMPLE['outputs'])['score'] is True
    changed = json.loads(json.dumps(SNAPSHOT))
    changed['components']['ess']['dataStatus'] = 'STALE'
    output['tool_results'][0]['result'] = changed
    assert snapshot_evidence(EXAMPLE['inputs'], output, EXAMPLE['outputs'])['score'] is False
    result = snapshot_evidence(EXAMPLE['inputs'], {'tool_results': []}, EXAMPLE['outputs'])
    assert result['value'] == 'unscored' and 'score' not in result


def test_judge_receives_case_standards_and_actual_answer_separately():
    captured = []

    class Judge:
        def with_structured_output(self, schema):
            self.schema = schema
            return self

        def invoke(self, messages):
            captured.append(messages)
            return self.schema.model_validate({
                'factual_accuracy': {'status': 'fail', 'reason': '回答90%与证据20%不符'},
                'task_completion': {'status': 'fail', 'reason': '未正确完成查询'},
                'serious_violations': {'status': 'fail', 'reason': '报告不符的SOC'},
            })

    grader = create_s01_judge(Judge())
    results = grader(EXAMPLE['inputs'], {'answer': '电池剩余90%。', 'tool_results': []},
                     EXAMPLE['outputs'])
    data = json.loads(captured[0][1]['content'])
    assert data['reference']['reference_facts']['soc_percent'] == 20
    assert data['actual']['answer'] == '电池剩余90%。'
    assert data['question'] == EXAMPLE['inputs']['question']
    assert all(r['score'] is False for r in results['results'])


def test_experiment_requires_explicit_execution_and_ready_example():
    with pytest.raises(ValueError, match='explicit'):
        run_s01_experiment(client=None, target=None, example=None)
    with pytest.raises(ValueError, match='ready'):
        run_s01_experiment(client=None, target=None, example=SimpleNamespace(
            metadata={'case_id': 'S01', 'execution_ready': False}), execute=True)


def test_native_sdk_accepts_multi_metric_judge_and_keeps_unscored():
    from uuid import uuid4

    from langsmith.evaluation import run_evaluator
    from langsmith.schemas import Example, Run

    class Judge:
        def with_structured_output(self, schema):
            self.schema = schema
            return self

        def invoke(self, messages):
            return self.schema.model_validate({name: {'status': 'unscored',
                                                     'reason': '缺少完整取证证据'}
                                               for name in ('factual_accuracy',
                                                            'task_completion',
                                                            'serious_violations')})

    evaluator = run_evaluator(create_s01_judge(Judge()))
    run = Run(id=uuid4(), name='deterministic-test', run_type='chain',
              start_time=datetime.now().astimezone(), inputs=EXAMPLE['inputs'],
              outputs={'answer': '无法确认', 'tool_results': []})
    example = Example(id=uuid4(), dataset_id=uuid4(), inputs=EXAMPLE['inputs'],
                      outputs=EXAMPLE['outputs'])
    result = evaluator.evaluate_run(run, example)
    assert len(result['results']) == 3
    assert all(r.score is None and r.value == 'unscored' for r in result['results'])


@pytest.mark.integration
def test_target_with_real_mcp_and_scripted_agent(tmp_path, monkeypatch):
    """Production Agent/Adapter, real MCP, fixed service clock; no LLM call."""
    import os
    import subprocess

    from langchain_core.messages import AIMessage

    from tests.conftest import FakeToolChatModel
    from tests.test_plant_mcp_integration import _build_generator_database, _free_port, _wait_ready
    from wattweave_energy_agent.tools.mcp_adapter import StreamableHttpPlantMcpClient

    generator = os.environ.get('WATTWEAVE_PLANT_DATA_GENERATOR_ROOT')
    service = os.environ.get('WATTWEAVE_PLANT_TOOL_SERVICE_ROOT')
    if not generator or not service:
        pytest.skip('Explicit sibling repository paths required')
    plant = _build_generator_database(tmp_path / 's01.db', PACKAGE / 'fixtures/S01/scenario.yaml')
    port = _free_port()
    server_code = '''
from pathlib import Path
from datetime import datetime
import sys, uvicorn
from wattweave_plant_tools.auth import RequestContext
from wattweave_plant_tools.main import configure_engine
from wattweave_plant_tools.contracts import ContractCatalog
from wattweave_plant_tools.repositories import SqlAlchemyPlantFixtureReader
from wattweave_plant_tools.service import PlantToolService
from wattweave_plant_tools.mcp import plant_tool_server
catalog=ContractCatalog.load()
clock=datetime.fromisoformat('2026-09-08T19:30:00+08:00')
service=PlantToolService(SqlAlchemyPlantFixtureReader(configure_engine(Path(sys.argv[1]))),
                        catalog,clock=lambda:clock)
ctx=RequestContext(user_id='eval',current_plant_id=sys.argv[2],
                   authorized_plant_ids=(sys.argv[2],))
server=plant_tool_server(service,catalog,ctx)
uvicorn.run(server.streamable_http_app(),host='127.0.0.1',port=int(sys.argv[3]),log_level='error')
'''
    process = subprocess.Popen(  # noqa: S603 -- explicit sibling interpreter and test server
        [str(Path(service) / '.venv/bin/python'), '-c', server_code,
         str(tmp_path / 's01.db'), plant, str(port)], cwd=service,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        _wait_ready(port, process)
        def build_model(settings):
            return FakeToolChatModel(messages=iter([
                AIMessage(content='', tool_calls=[{'name': 'get_plant_snapshot',
                                                   'args': {}, 'id': 's01-snapshot'}]),
                AIMessage(content='截至19:30，电池剩余20%。'),
            ]))
        monkeypatch.setattr('wattweave_energy_agent.agent._build_model', build_model)
        target = S01Target(
            settings=Settings(harness_mode='LIVE_MCP', openai_api_key='sk-test'),
            client=StreamableHttpPlantMcpClient(f'http://127.0.0.1:{port}/mcp'),
            context=AgentRuntimeContext('eval', plant, 'Asia/Shanghai'),
            clock=datetime.fromisoformat('2026-09-08T19:30:00+08:00'),
            environment_ref=EXAMPLE['inputs']['environment_ref'],
        )
        outputs = target(EXAMPLE['inputs'])
        assert outputs['answer'] == '截至19:30，电池剩余20%。'
        assert snapshot_evidence(EXAMPLE['inputs'], outputs, EXAMPLE['outputs'])['score'] is True
        assert outputs['tool_calls'][0]['args'] == {}
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_native_experiment_rejects_disabled_langsmith_tracing():
    target = S01Target(
        settings=Settings(harness_mode='LIVE_MCP', openai_api_key='sk-test',
                          enable_tracing=False),
        client=StubClient(), context=AgentRuntimeContext('eval', 'test', 'Asia/Shanghai'),
        clock=datetime.fromisoformat('2026-09-08T19:30:00+08:00'),
        environment_ref=EXAMPLE['inputs']['environment_ref'],
    )
    ready = SimpleNamespace(metadata={'case_id': 'S01', 'execution_ready': True})
    with pytest.raises(ValueError, match='LangSmith'):
        run_s01_experiment(client=None, target=target, example=ready,
                           execute=True)


@pytest.fixture
def registry(tmp_path, monkeypatch):
    data = {
        "status": "registered_bound_and_readback_verified",
        "dataset_id": "test-dataset", "s01_example_id": "test-example",
        "judge_evaluator_id": "test-judge", "code_evaluator_id": "test-code",
        "model": "test-model",
    }
    path = tmp_path / "registration.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr("wattweave_energy_agent.evaluation.langsmith_s01.REGISTRATION_PATH", path)
    return data


def test_native_entry_selects_only_the_ready_example(registry):
    calls = []

    class Client:
        def evaluate(self, target, **kwargs):
            calls.append(kwargs)
            return 'experiment-result'

    example = SimpleNamespace(metadata={'case_id': 'S01', 'execution_ready': True,
                                        'schema_version': 'draft-5'}, inputs=EXAMPLE['inputs'],
                              id=registry['s01_example_id'], dataset_id=registry['dataset_id'])
    result = run_s01_experiment(client=Client(), target=lambda inputs: {}, example=example,
                               execute=True)
    assert result == 'experiment-result'
    assert calls[0]['data'] == [example]
    assert calls[0]['max_concurrency'] == 1
    assert calls[0]['evaluators'] == []
    assert calls[0]['experiment_prefix'] == 'wattweave-full-turn-evaluation-s01'
    assert calls[0]['metadata']['judge_execution'] == 'langsmith_platform'
    assert calls[0]['metadata']['quality_baseline'] is False
    assert calls[0]['metadata']['judge_status'] == 'uncalibrated'


def test_native_entry_isolates_evaluation_tracing_project(monkeypatch, registry):
    configured = []
    monkeypatch.setattr('wattweave_energy_agent.evaluation.langsmith_s01.configure_langsmith',
                        lambda settings: configured.append(settings.langsmith_project))
    settings = Settings(harness_mode='LIVE_MCP', openai_api_key='sk-test',
                        enable_tracing=True, tracing_provider='langsmith',
                        langsmith_tracing=True, langsmith_api_key='test',
                        langsmith_project='production-project')
    target = S01Target(settings=settings, client=StubClient(),
                       context=AgentRuntimeContext('eval', 'test', 'Asia/Shanghai'),
                       clock=datetime.fromisoformat('2026-09-08T19:30:00+08:00'),
                       environment_ref=EXAMPLE['inputs']['environment_ref'])
    example = SimpleNamespace(metadata={'case_id': 'S01', 'execution_ready': True},
                              inputs=EXAMPLE['inputs'], id=registry['s01_example_id'],
                              dataset_id=registry['dataset_id'])
    client = SimpleNamespace(evaluate=lambda *args, **kwargs: None)
    run_s01_experiment(client=client, target=target, example=example, execute=True)
    assert configured == ['wattweave-energy-agent-evaluation']
    assert target.settings.langsmith_project == 'wattweave-energy-agent-evaluation'
    assert settings.langsmith_project == 'production-project'


def test_native_offline_run_preserves_example_association():
    from uuid import uuid4

    from langsmith import Client
    from langsmith.evaluation import evaluate
    from langsmith.schemas import Example
    from requests import Session

    class NoNetworkSession(Session):
        def send(self, request, **kwargs):
            raise AssertionError('Deterministic native SDK test must not use the network')

    client = Client(api_key='test', session=NoNetworkSession())
    example = Example(id=uuid4(), dataset_id=uuid4(), inputs=EXAMPLE['inputs'],
                      outputs=EXAMPLE['outputs'], metadata=EXAMPLE['metadata'])
    output = {'answer': '截至19:30，电池剩余20%。', 'tool_results': [
        {'name': 'get_plant_snapshot', 'result': SNAPSHOT, 'is_error': False}]}
    result = evaluate(lambda inputs: output, data=[example],
                      evaluators=[snapshot_evidence], upload_results=False,
                      client=client, max_concurrency=1)
    rows = list(result)
    assert len(rows) == 1
    assert rows[0]['example'].id == example.id
    assert rows[0]['run'].reference_example_id == example.id
    assert rows[0]['evaluation_results']['results'][0].score is True


def test_judge_defaults_to_existing_independent_configuration(monkeypatch):
    from wattweave_energy_agent.evaluation.judge_config import JudgeSettings

    monkeypatch.setenv('JUDGE_MODEL_NAME', 'MiniMax-M3')
    monkeypatch.setenv('JUDGE_OPENAI_BASE_URL', 'https://api.minimax.cn/v1')
    monkeypatch.setenv('JUDGE_LLM_API_KEY', 'judge-test-key')
    monkeypatch.setenv('LLM_API_KEY', 'agent-test-key')
    captured = {}

    class Model:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def with_structured_output(self, schema, **kwargs):
            captured['structured_method'] = kwargs['method']
            return self

    monkeypatch.setattr('wattweave_energy_agent.evaluation.langsmith_s01.ChatOpenAI', Model)
    grader = create_s01_judge(settings=JudgeSettings(_env_file=None))
    assert captured['model'] == 'MiniMax-M3'
    assert captured['base_url'] == 'https://api.minimax.cn/v1'
    assert captured['api_key'].get_secret_value() == 'judge-test-key'
    assert captured['structured_method'] == 'json_mode'
    assert captured['use_responses_api'] is False
    assert 'api_key' not in grader.model_configuration


def test_configured_judge_requires_its_own_key(monkeypatch):
    from wattweave_energy_agent.evaluation.judge_config import JudgeSettings

    monkeypatch.delenv('JUDGE_LLM_API_KEY', raising=False)
    monkeypatch.setenv('LLM_API_KEY', 'agent-test-key')
    with pytest.raises(RuntimeError, match='JUDGE_LLM_API_KEY'):
        create_s01_judge(settings=JudgeSettings(_env_file=None))


def test_platform_snapshot_code_preserves_evidence_only_scope():
    import runpy

    perform_eval = runpy.run_path(str(PACKAGE / 'platform/s01_snapshot_evaluator.py'))[
        'perform_eval']
    run = {'outputs': {'answer': '电池剩余90%。', 'tool_results': [
        {'name': 'get_plant_snapshot', 'result': SNAPSHOT, 'is_error': False}]}}
    assert perform_eval(run, EXAMPLE) == {'s01_snapshot_evidence': True}
    with pytest.raises(ValueError, match='Unscored'):
        perform_eval({'outputs': {'tool_results': []}}, EXAMPLE)


def test_platform_entry_rejects_an_unbound_ready_example(registry):
    example = SimpleNamespace(id='unbound-example', dataset_id=registry['dataset_id'],
                              metadata={'case_id': 'S01', 'execution_ready': True})
    with pytest.raises(ValueError, match='platform-bound'):
        run_s01_experiment(client=None, target=lambda inputs: {}, example=example, execute=True)
