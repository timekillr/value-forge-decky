import asyncio
import unittest
import tempfile
from pathlib import Path
from companion_server import CompanionServer, ApiError


class StopTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_invalidates_queued_work_across_restart(self):
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def action(*args, **kwargs):
            calls.append(1)
            started.set()
            await release.wait()
            return {}

        with tempfile.TemporaryDirectory() as directory:
            from unittest.mock import Mock
            plugin = Mock(rename_group=action)
            server = CompanionServer(plugin, Path(directory), '127.0.0.1', 0)
            await server.enable(True)
            try:
                server.begin_pairing()
                server.pair({'code': server.pair_code, 'device_name': 'Test'})
                device = next(iter(server.config['devices'].values()))

                def queue(n):
                    return asyncio.create_task(server.dispatch(device, {
                        'method': 'rename_group', 'args': {}, 'request_id': f'request-{n}',
                        'expected_session_id': 'fixture'}))

                first = queue(1)
                await asyncio.wait_for(started.wait(), 3)
                second = queue(2)
                await asyncio.sleep(0)
                self.assertEqual(len(server.commands), 2)
                await server.enable(False)
                with self.assertRaises(ApiError):
                    await queue(3)
                await server.enable(True)
                release.set()
                await first
                with self.assertRaises(ApiError):
                    await second
                self.assertEqual(len(calls), 1)
                await queue(4)
                self.assertEqual(len(calls), 2)
            finally:
                release.set()
                await server.close(cancel_commands=True)
