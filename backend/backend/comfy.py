"""Server-side ComfyUI adapter boundary. No arbitrary host or workflow JSON from browsers."""
import os
from typing import Protocol
import httpx

WORKFLOWS = [{
    'id': 'ref2va-v1', 'name': 'Ref2VA 视频候选', 'version': 1,
    'configured': False, 'status': 'awaiting_configuration',
    'description': '等待导入已验证的 API 格式工作流与节点参数映射。',
    'parameters': {
        'prompt': {'type': 'string', 'max_length': 4000},
        'steps': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 50},
        'seed': {'type': 'integer', 'minimum': 0, 'maximum': 9007199254740991},
        'duration_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 10, 'default': 10},
    },
}]

class GenerationAdapter(Protocol):
    async def health(self) -> dict: ...
    async def submit(self, workflow: dict, client_id: str) -> dict: ...
    async def history(self, prompt_id: str) -> dict: ...
    async def queue(self) -> dict: ...

class ComfyHTTPAdapter:
    def __init__(self, base_url=None):
        self.base_url = (base_url or os.getenv('COMFYUI_URL', '')).rstrip('/')
        if self.base_url and not self.base_url.startswith(('http://', 'https://')):
            raise ValueError('COMFYUI_URL must be HTTP(S)')

    async def _request(self, method, path, **kwargs):
        if not self.base_url:
            raise RuntimeError('COMFYUI_URL is not configured')
        async with httpx.AsyncClient(base_url=self.base_url, timeout=10, trust_env=False, follow_redirects=False) as client:
            response = await client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()

    async def health(self):
        await self._request('GET', '/system_stats')
        return {'reachable': True}

    async def submit(self, workflow, client_id):
        return await self._request('POST', '/prompt', json={'prompt': workflow, 'client_id': client_id})

    async def history(self, prompt_id):
        from urllib.parse import quote
        return await self._request('GET', '/history/' + quote(prompt_id, safe=''))

    async def queue(self):
        return await self._request('GET', '/queue')

    async def cancel_queued(self, prompt_id):
        return await self._request('POST', '/queue', json={'delete': [prompt_id]})
