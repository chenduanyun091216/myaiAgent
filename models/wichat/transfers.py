"""Ephemeral direct transfer invitations and bounded SDP exchange."""
import json
import re
import time

from redis.exceptions import WatchError


LEASE_SECONDS = 45
MAX_INVITES = 6
MAX_FILE_SIZE = 8 * 1024 ** 3
MAX_SDP_SIZE = 12_000
PRESENCE_SECONDS = 16
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
ACTIONS = {"list", "create", "claim", "poll", "offer", "answer", "complete", "reset", "cancel", "release"}
EXTRA_FIELDS = {"create": {"name", "size"}, "offer": {"peer", "sdp"},
                "answer": {"peer", "sdp"}, "reset": {"peer"}}


class TransferError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _id(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise TransferError("直传标识无效")
    return value


def _public(item):
    return {key: item[key] for key in ("id", "name", "size", "sender")} | {
        "busy": item.get("peer") is not None,
        "automatic": bool(item.get("recipient")),
    }


def _apply(items, user, login, action, data, now, recipient=None):
    items[:] = [item for item in items if item["until"] > now]
    for item in items:
        if not item.get("cancelled") and item.get("peer") and item["peer"]["until"] <= now:
            for key in ("peer", "offer", "answer"):
                item.pop(key, None)
    if action == "list":
        return {"items": [_public(item) for item in items if not item.get("cancelled")]}

    invite_id, tab = _id(data.get("id")), _id(data.get("tab"))
    item = next((row for row in items if row["id"] == invite_id), None)
    identity = {"user": user, "login": login, "tab": tab}
    if action == "create" and item is None:
        name, size = data.get("name"), data.get("size")
        if not isinstance(name, str) or not 0 < len(name) <= 255 or re.search(r"[\\/\x00-\x1f\x7f]", name):
            raise TransferError("文件名无效")
        if type(size) is not int or not 0 <= size <= MAX_FILE_SIZE:
            raise TransferError("直传文件不能超过 8 GiB")
        live = [row for row in items if not row.get("cancelled")]
        if len(live) >= MAX_INVITES or any(row["sender"] == user for row in live):
            raise TransferError("当前已有直传邀请，请关闭已有邀请后重试", 409)
        item = dict(id=invite_id, name=name, size=size, sender=user, owner=identity, until=now + LEASE_SECONDS)
        if recipient:
            item["recipient"] = recipient
        items.append(item)
    if item is None:
        if action == "release":
            return {}
        raise TransferError("直传邀请已结束或发送方已离线", 410)

    owner = item["owner"] == identity
    peer = item.get("peer")
    receiver = peer and peer["identity"] == identity
    if item.get("cancelled"):
        if owner or receiver or (action == "claim" and item.get("recipient") == user):
            return {"cancelled": True}
        raise TransferError("此直传会话未在当前窗口开启或已结束", 403)
    if action == "complete":
        if not owner:
            raise TransferError("只有发送方可以记录直传结果", 403)
        if not item.get("negotiated"):
            raise TransferError("直传尚未完成协商", 409)
        return {"item": _public(item)}
    if action == "claim" and item["sender"] != user:
        if item.get("recipient") and item["recipient"] != user:
            raise TransferError("无权领取该文件", 403)
        if peer and peer["identity"] != identity:
            raise TransferError("发送方正在传输，请稍后再领取", 409)
        if not peer:
            peer = item["peer"] = dict(identity=identity, until=now + LEASE_SECONDS)
    receiver = peer and peer["identity"] == identity
    if not owner and not receiver:
        raise TransferError("此直传会话未在当前窗口开启或已结束", 403)

    if action == "cancel":
        item.update(cancelled=True, until=now + LEASE_SECONDS)
        item.pop("offer", None)
        item.pop("answer", None)
        cancelled = sorted((row for row in items if row.get("cancelled")), key=lambda row: row["until"])
        for old in cancelled[:-MAX_INVITES]:
            items.remove(old)
        return {"cancelled": True}

    if action == "reset":
        if not owner:
            raise TransferError("只有发送方可以重置直传", 403)
        if peer and data.get("peer") == peer["identity"]["tab"]:
            for key in ("peer", "offer", "answer"):
                item.pop(key, None)
            peer = None
    if action == "release":
        if owner:
            items.remove(item)
        else:
            for key in ("peer", "offer", "answer"):
                item.pop(key, None)
        return {}
    if action in {"offer", "answer"}:
        if not peer or (action == "offer") != owner or (action == "answer" and "offer" not in item):
            raise TransferError("直传协商已失效", 409)
        if data.get("peer") != peer["identity"]["tab"]:
            raise TransferError("接收方已变更，请重新连接", 409)
        sdp = data.get("sdp")
        if not isinstance(sdp, str) or len(sdp) > MAX_SDP_SIZE or not sdp.startswith("v=0\r\n"):
            raise TransferError("直传协商数据无效")
        if action in item and item[action] != sdp:
            raise TransferError("直传已在协商中", 409)
        item[action] = sdp
        if action == "answer":
            item["negotiated"] = True
    (item if owner else peer)["until"] = now + LEASE_SECONDS
    return {
        "item": _public(item),
        "peer": peer["identity"]["tab"] if peer else None,
        "participant": peer["identity"]["user"] if owner and peer else item["sender"],
        "sdp": item.get("answer" if owner else "offer"),
    }


def _items_key(conversation):
    return f"wichat:direct-transfer:{conversation}"


def _inbox_key(user):
    return f"wichat:transfer-inbox:{user}"


async def inbox(redis, user, available):
    key = _inbox_key(user)
    now = time.time()
    async with redis.pipeline() as pipe:
        if available:
            pipe.set(f"wichat:transfer-online:{user}", "1", ex=PRESENCE_SECONDS)
        pipe.zremrangebyscore(key, "-inf", now)
        pipe.zrange(key, 0, 19, desc=True)
        rooms = (await pipe.execute())[-1]
    if not rooms:
        return []
    raw = await redis.mget([_items_key(room) for room in rooms])
    return [_public(item) | {"conversation": room}
            for room, payload in zip(rooms, raw)
            for item in json.loads(payload or "[]")
            if item.get("recipient") == user and item["until"] > now and not item.get("cancelled")]


async def exchange(redis, conversation, user, login, data, recipient=None):
    action = data.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise TransferError("直传操作无效")
    if set(data) - ({"action", "id", "tab"} | EXTRA_FIELDS.get(action, set())):
        raise TransferError("直传接口只接收邀请和协商信息")
    key = _items_key(conversation)
    if action == "list":
        return _apply(json.loads(await redis.get(key) or "[]"), user, login, action, data, time.time())
    for _ in range(8):
        try:
            async with redis.pipeline() as pipe:
                await pipe.watch(key)
                items = json.loads(await pipe.get(key) or "[]")
                now = time.time()
                if recipient and action == "create" and not await pipe.exists(f"wichat:transfer-online:{recipient}"):
                    raise TransferError("接收人不在线，请对方打开管理台后重试", 409)
                result = _apply(items, user, login, action, data, now, recipient)
                pipe.multi()
                if items:
                    pipe.set(key, json.dumps(items, ensure_ascii=False), ex=LEASE_SECONDS)
                else:
                    pipe.delete(key)
                if recipient and action == "create":
                    pipe.zadd(_inbox_key(recipient), {conversation: now + LEASE_SECONDS})
                    pipe.expire(_inbox_key(recipient), LEASE_SECONDS)
                await pipe.execute()
                return result
        except WatchError:
            continue
    raise TransferError("直传请求繁忙，请重试", 409)
