"""Title authority and retry recovery in a disposable PostgreSQL schema."""
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import ConnectionPool

from wattweave_energy_agent.server.storage import PostgresThreadStore


@pytest.mark.skipif(not os.environ.get('WATTWEAVE_TEST_DATABASE_URL'),
                    reason='Explicit test database required')
def test_title_claims_survive_restart_and_guard_late_writes():
    url = os.environ['WATTWEAVE_TEST_DATABASE_URL']
    schema = 'title_test_' + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with ConnectionPool(make_conninfo(url, options=f'-csearch_path={schema}')) as pool:
            store = PostgresThreadStore(pool)
            store.setup()
            store.register('u', 'p', 't')
            assert store.claim_title('t', 'first', 'a') == (1, 'first')
            assert store.get('u', 't').title == 'first'
            assert store.claim_title('t', 'later', 'b') is None
            store.setup()  # service restart invalidates the abandoned attempt
            assert store.claim_title('t', 'later', 'b') == (2, 'first')
            store.finish_title('t', 'a', 'stale')
            assert store.get('u', 't').title == 'first'
            store.finish_title('t', 'b', None)
            assert store.claim_title('t', 'later', 'c') == (3, 'first')
            store.finish_title('t', 'c', None)
            assert store.claim_title('t', 'later', 'd') is None
            store.register('u', 'p', 'manual')
            store.claim_title('manual', 'first', 'e')
            with pool.connection() as conn:
                conn.execute("UPDATE agent_threads SET title='Mine', title_source='user' "
                             "WHERE thread_id='manual'")
            store.finish_title('manual', 'e', 'Auto')
            assert store.get('u', 'manual').title == 'Mine'
            assert store.claim_title('manual', 'later', 'f') is None
            store.register('u', 'p', 'success')
            store.claim_title('success', 'first', 'g')
            store.finish_title('success', 'g', 'Finished')
            assert store.get('u', 'success').title_source == 'auto'
            assert store.claim_title('success', 'later', 'h') is None
            assert store.begin_delete('u', 'success')
            store.finish_delete('u', 'success')
            store.finish_title('success', 'g', 'Late')
            assert store.get('u', 'success') is None
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
