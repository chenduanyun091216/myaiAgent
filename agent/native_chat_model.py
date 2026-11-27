"""Preserve provider-specific Chat Completions fields needed by native tools."""
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI


class NativeChatModel(ChatOpenAI):
    def _create_chat_result(self, response, generation_info=None):
        result = super()._create_chat_result(response, generation_info)
        data = response if isinstance(response, dict) else response.model_dump(warnings=False)
        for generation, choice in zip(result.generations, data['choices']):
            raw = choice.get('message', {})
            if 'reasoning_content' in raw:
                generation.message.additional_kwargs['reasoning_content'] = raw['reasoning_content']
        return result

    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        original = self._convert_input(input_).to_messages()
        for message, raw in zip(original, payload.get('messages', ())):
            if isinstance(message, AIMessage) and 'reasoning_content' in message.additional_kwargs:
                raw['reasoning_content'] = message.additional_kwargs['reasoning_content']
            if isinstance(message.content, list) and any(isinstance(block, dict) and block.get('type') == 'file'
                                                         for block in message.content):
                raw['content'] = message.content
        return payload
