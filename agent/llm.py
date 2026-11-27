"""Configured asynchronous LangChain model for native Agents."""

import httpx

from config import config


def _chat_model_options(model_id, role, connection=None):
    from models.manager.connections import resolve_model

    connection = connection or resolve_model(model_id, role=role)
    settings = connection.settings
    options = dict(
        model=settings['model'], api_key=connection.secret, base_url=settings['base_url'],
        temperature=0, http_socket_options=(), use_responses_api=False,
        timeout=httpx.Timeout(config.LLM_TIMEOUT, connect=config.LLM_CONNECT_TIMEOUT),
        max_retries=config.LLM_REQUEST_MAX_RETRIES,
    )
    if settings['provider'] == 'deepseek':
        thinking = settings['thinking']
        options['extra_body'] = {'thinking': {'type': 'disabled' if thinking == 'disabled' else 'enabled'}}
        if thinking != 'disabled':
            options['extra_body']['reasoning_effort'] = thinking
            options['disable_streaming'] = True
    return options


async def acreate_chat_model(model_name=None, *, connection=None):
    """Construct an async-only SDK model borrowing its loop's managed clients."""
    from agent.async_llm_transport import GatedAsyncTransport
    from client.async_resources import current_resources
    from utils.async_boundary import call_service

    resources = current_resources()
    if resources is None:
        raise RuntimeError('Async Agent LLM requires an application/execution scope')
    options = await call_service(_chat_model_options, model_name, 'agent', connection)
    upstream = await resources.http_client('agent-llm-upstream')
    options['http_async_client'] = await resources.http_client(
        'agent-llm',
        transport=GatedAsyncTransport(upstream),
    )

    def create():
        from agent.native_chat_model import NativeChatModel

        def reject_sync(_request):
            raise RuntimeError('This Agent model must be invoked asynchronously')

        # The SDK initializes both entry points. The sync guard has no sockets
        # and prevents an accidental .invoke from bypassing the async gate.
        options['http_client'] = httpx.Client(transport=httpx.MockTransport(reject_sync), trust_env=False)
        return NativeChatModel(**options)

    return await call_service(create)
