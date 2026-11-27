"""Invalidate shared aggregates after relevant HTTP mutations commit."""

import re

from models.manager.summary_cache import ainvalidate_summaries

_RELEVANT = re.compile(r'^/myai/apijson/(?:chromadb(?:/|$)|manager/(?:knowledge|files|templates|users|roles|scheduler|data-distribution|data-integration|data-import|workflows)(?:/|$))')
_READ_END = re.compile(r'/(?:query|list|get|count|collections|home|stats|options|tables|connection|tb-names|preview|node-types|published|runs)$')

_READ_DETAIL = re.compile(r'^/myai/apijson/(?:chromadb/(?:check|import/status)|manager/(?:files/[a-fA-F0-9]{32}/text|workflows/[0-9]+(?:/runs/[0-9]+)?|scheduler/(?:tasks|runs)/[0-9]+))$')


def is_summary_mutation(path, method):
    if method not in {'POST', 'PUT', 'PATCH', 'DELETE'} or not _RELEVANT.match(path):
        return False
    return method != 'POST' or not (_READ_END.search(path) or _READ_DETAIL.match(path))


class ManagerSummaryInvalidationMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not is_summary_mutation(scope['path'], scope['method']):
            return await self.app(scope, receive, send)

        async def invalidate_send(message):
            if message['type'] == 'http.response.start' and 200 <= message['status'] < 300:
                await ainvalidate_summaries()
            await send(message)

        await self.app(scope, receive, invalidate_send)
