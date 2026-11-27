"""Small helpers for preserving the chat server-sent event wire format."""

import json


def encode_json_event(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
