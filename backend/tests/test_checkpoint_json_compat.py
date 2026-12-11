"""Fresh processes read legacy JSON blobs and typed application checkpoints."""

import os
import subprocess
import sys
from uuid import uuid4

import pytest

CHILD = r'''
import asyncio, json, selectors, sys
from app.core.checkpoint import open_checkpointer
from app.core.config import Settings
from app.modules.agents.contracts import AnalyticsPlan, SourceQueryProposal, SourceQueryPlan
from langgraph.checkpoint.base import empty_checkpoint

async def main():
    thread, phase = sys.argv[1:]
    config = {'configurable': {'thread_id': thread, 'checkpoint_ns': ''}}
    async with open_checkpointer(Settings()) as saver:
        if phase == 'write':
            checkpoint = empty_checkpoint()
            checkpoint['channel_values'] = {
                'legacy': {'admin': False, '中文': '旧JSON'},
                'analytics': AnalyticsPlan(operation='describe', parameters={'columns': ['净额.CNY']}),
                'query': SourceQueryProposal(status='ready', plan=SourceQueryPlan(
                    sql='SELECT amount FROM public.orders', tables=[{'schema_name': 'public', 'table_name': 'orders'}], definition='订单金额')),
            }
            checkpoint['channel_versions'] = {key: '1' for key in checkpoint['channel_values']}
            await saver.aput(config, checkpoint, {'source': 'input', 'step': -1, 'parents': {}}, checkpoint['channel_versions'])
            # Exact pre-replacement UTF-8 JSON wire format; no old vulnerable package needed.
            await saver.conn.execute(
                'UPDATE checkpoint_blobs SET type=%s, blob=%s WHERE thread_id=%s AND channel=%s',
                ('json', br'{"admin":false,"\u4e2d\u6587":"\u65e7JSON"}', thread, 'legacy'))
        elif phase == 'read_write':
            saved = await saver.aget_tuple(config)
            values = saved.checkpoint['channel_values']
            assert values['legacy'] == {'admin': False, '中文': '旧JSON'}
            assert isinstance(values['analytics'], AnalyticsPlan), type(values['analytics'])
            assert isinstance(values['query'], SourceQueryProposal), type(values['query'])
            assert values['analytics'].parameters.columns == ['净额.CNY']
            checkpoint = empty_checkpoint()
            checkpoint['channel_values'] = {**values, 'resumed': {'count': 0, '中文': '重启后写入'}}
            checkpoint['channel_versions'] = {key: '2' for key in checkpoint['channel_values']}
            await saver.aput(saved.config, checkpoint, {'source': 'loop', 'step': 0, 'parents': {}}, checkpoint['channel_versions'])
        elif phase == 'read_again':
            saved = await saver.aget_tuple(config)
            assert saved.checkpoint['channel_values']['resumed'] == {'count': 0, '中文': '重启后写入'}
            assert saved.checkpoint['channel_values']['legacy']['admin'] is False
        elif phase == 'cleanup':
            await saver.adelete_thread(thread)

asyncio.run(main(), loop_factory=(lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())) if sys.platform == 'win32' else None)
'''


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PG checkpoint")
def test_legacy_json_and_typed_checkpoints_survive_two_process_restarts():
    thread = "json-compat-" + uuid4().hex
    try:
        for phase in ("write", "read_write", "read_again"):
            result = subprocess.run([sys.executable, "-c", CHILD, thread, phase], capture_output=True, text=True, timeout=30)
            assert result.returncode == 0, result.stderr
    finally:
        subprocess.run([sys.executable, "-c", CHILD, thread, "cleanup"], check=True, capture_output=True, timeout=30)
