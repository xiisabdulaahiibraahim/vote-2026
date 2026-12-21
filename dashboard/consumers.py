import asyncio
import json
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.utils import timezone

from accounts.services import is_dashboard_user
from voting.services import compute_results_payload


class ResultsConsumer(AsyncWebsocketConsumer):
    GROUP_NAME = 'results_live'

    async def connect(self):
        user = self.scope.get('user')
        allowed = await database_sync_to_async(is_dashboard_user)(user)
        if not allowed:
            await self.close(code=4403)
            return

        await self.channel_layer.group_add(self.GROUP_NAME, self.channel_name)
        await self.accept()

        payload = await database_sync_to_async(compute_results_payload)(True)
        await self.send(text_data=json.dumps({'type': 'results_update', 'data': payload}))

        # 1-second live heartbeat + auto-close check
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    async def disconnect(self, close_code):
        if hasattr(self, '_heartbeat_task'):
            self._heartbeat_task.cancel()
        await self.channel_layer.group_discard(self.GROUP_NAME, self.channel_name)

    async def _heartbeat_loop(self):
        try:
            while True:
                await asyncio.sleep(1)
                await self.send(
                    text_data=json.dumps({
                        'type': 'heartbeat',
                        'timestamp': timezone.localtime(timezone.now()).isoformat(),
                    })
                )
        except asyncio.CancelledError:
            pass

    async def results_message(self, event):
        await self.send(text_data=json.dumps({'type': 'results_update', 'data': event['data']}))
