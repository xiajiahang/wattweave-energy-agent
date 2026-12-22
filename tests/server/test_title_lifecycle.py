"""Title attempts preserve the opening input and cannot overwrite newer authority."""
from dataclasses import replace

from wattweave_energy_agent.server.threads import ThreadRegistry


def test_title_attempts_are_bounded_and_keep_first_input() -> None:
    store = ThreadRegistry()
    store.register('u', 'p', 't')
    assert store.claim_title('t', 'opening', 'a') == (1, 'opening')
    row = store.get('u', 't')
    assert row and row.title == 'opening'
    assert store.claim_title('t', 'later', 'duplicate') is None
    store.finish_title('t', 'a', None)
    assert store.claim_title('t', 'later', 'b') == (2, 'opening')
    store.finish_title('t', 'a', 'stale')
    assert store.get('u', 't').title == 'opening'
    store.finish_title('t', 'b', None)
    assert store.claim_title('t', 'later', 'c') == (3, 'opening')
    store.finish_title('t', 'c', None)
    assert store.claim_title('t', 'later', 'd') is None


def test_title_results_do_not_overwrite_user_title_or_deleted_thread() -> None:
    store = ThreadRegistry()
    store.register('u', 'p', 't')
    store.claim_title('t', 'opening', 'a')
    store._by_user['u'][0] = replace(store.get('u', 't'), title='Mine', title_source='user')
    store.finish_title('t', 'a', 'Auto')
    assert store.get('u', 't').title == 'Mine'
    assert store.claim_title('t', 'later', 'b') is None
    store.finish_delete('u', 't')
    store.finish_title('t', 'a', 'Auto')
    assert store.get('u', 't') is None


async def test_background_title_does_not_block_and_shutdown_recovers(monkeypatch) -> None:
    import asyncio

    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.context import AgentRuntimeContext
    from wattweave_energy_agent.server import titles

    entered = asyncio.Event()
    async def slow(*args, **kwargs):
        entered.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(titles, 'generate_title', slow)
    store = ThreadRegistry()
    store.register('u', 'p', 't')
    tasks = titles.TitleTasks(Settings(_env_file=None, openai_api_key='test'), store, None)
    context = AgentRuntimeContext(user_id='u', plant_id='p', timezone='UTC')
    await tasks.start('t', 'opening', context)
    assert store.get('u', 't').title == 'opening'
    await entered.wait()
    await tasks.close(grace_seconds=0)
    assert store.get('u', 't').title_status == 'fallback'
    assert not tasks.tasks


async def test_http_title_is_visible_before_agent_and_does_not_hold_run(monkeypatch):
    import asyncio

    import httpx

    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.server import titles
    from wattweave_energy_agent.server.app import create_app
    from wattweave_energy_agent.server.fake_runner import FakeAgentRunner

    entered = asyncio.Event()
    async def slow(*args, **kwargs):
        entered.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(titles, 'generate_title', slow)
    class CheckingRunner(FakeAgentRunner):
        async def astream(self, payload, **kwargs):
            tid = kwargs['config']['configurable']['thread_id']
            row = app.state.thread_registry.get('u1', tid)
            assert row.title == 'opening'
            async for event in super().astream(payload, **kwargs):
                yield event
    app = create_app(runner=CheckingRunner(), settings=Settings(
        _env_file=None, openai_api_key='test',
        WATTWEAVE_AGENT_DEV_AUTH_TOKEN='token', WATTWEAVE_AGENT_DEV_USER_ID='u1',  # noqa: S106
    ))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                                headers={'Authorization': 'Bearer token'}) as client:
        created = await client.post('/threads', json={'metadata': {'plantId': 'plant_demo'}})
        assert created.status_code == 200
        tid = created.json()['thread_id']
        response = await asyncio.wait_for(client.post(f'/threads/{tid}/runs/stream', json={
            'input': {'messages': [{'type': 'human', 'content': 'opening'}]}}), timeout=2)
        assert response.status_code == 200
        await entered.wait()
        assert not app.state.thread_registry.run_active(tid)
        rows = (await client.get('/threads')).json()
        assert rows[0]['title'] == 'opening'
        assert rows[0]['titleStatus'] == 'generating'
    await app.state.title_tasks.close(grace_seconds=0)


async def test_background_success_survives_observation_failure(monkeypatch):
    import asyncio

    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.context import AgentRuntimeContext
    from wattweave_energy_agent.server import titles

    async def generated(settings, text, usage, **kwargs):
        usage.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(
            content='Solar output', usage_metadata={'input_tokens': 10, 'output_tokens': 3,
                                                   'total_tokens': 13}))]]))
        return 'Solar output'
    class BrokenObservations:
        def save_turn(self, *args):
            raise RuntimeError('unavailable')
    monkeypatch.setattr(titles, 'generate_title', generated)
    store = ThreadRegistry()
    store.register('u', 'p', 't')
    tasks = titles.TitleTasks(Settings(_env_file=None, LLM_API_KEY='test',
                                      WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=True),
                             store, None, BrokenObservations())
    context = AgentRuntimeContext(user_id='u', plant_id='p', timezone='UTC')
    await tasks.start('t', 'opening', context)
    await asyncio.gather(*tasks.tasks)
    assert store.get('u', 't').title == 'Solar output'
    assert store.get('u', 't').title_status == 'done'
    assert store.claim_title('t', 'later', 'another') is None


async def test_cancelled_request_does_not_orphan_title_claim(monkeypatch):
    import asyncio
    import threading

    from wattweave_energy_agent.config import Settings
    from wattweave_energy_agent.context import AgentRuntimeContext
    from wattweave_energy_agent.server import titles

    store = ThreadRegistry()
    store.register('u', 'p', 't')
    entered, release = threading.Event(), threading.Event()
    original = store.claim_title
    def slow_claim(*args):
        entered.set()
        assert release.wait(2)
        return original(*args)
    monkeypatch.setattr(store, 'claim_title', slow_claim)
    tasks = titles.TitleTasks(Settings(_env_file=None), store, None)
    context = AgentRuntimeContext(user_id='u', plant_id='p', timezone='UTC')
    request = asyncio.create_task(tasks.start('t', 'opening', context))
    await asyncio.to_thread(entered.wait, 2)
    request.cancel()
    await asyncio.gather(request, return_exceptions=True)
    release.set()
    await asyncio.gather(*tasks.tasks)
    assert store.get('u', 't').title_status == 'fallback'
    assert store.claim_title('t', 'later', 'retry') == (2, 'opening')
