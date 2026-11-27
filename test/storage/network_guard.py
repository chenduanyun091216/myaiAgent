"""Tests may connect only to sockets/ports explicitly owned by their fixtures.

ASGI/MockTransport need no network permission. DNS and new TCP connections to
application services or real LLMs fail before any request body can be sent.
"""
from collections import Counter
from contextlib import contextmanager
import socket
from unittest.mock import patch

_unix = Counter()
_ports = Counter()
_blocked = []


@contextmanager
def allow_unix_socket(path):
    _unix[str(path)] += 1
    try:
        yield
    finally:
        _unix[str(path)] -= 1


@contextmanager
def allow_loopback_port(port):
    _ports[int(port)] += 1
    try:
        yield
    finally:
        _ports[int(port)] -= 1


def _tcp_allowed(host, port):
    try:
        return str(host).lower() in {'localhost', '127.0.0.1', '::1'} and _ports[int(port)] > 0
    except (TypeError, ValueError):
        return False


@contextmanager
def network_guard():
    connect, connect_ex, resolve = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def reject():
        _blocked[-1][0] += 1
        raise RuntimeError('Test attempted an undeclared network connection')

    def allowed(sock, address):
        if sock.family == socket.AF_UNIX:
            return _unix[str(address)] > 0
        return isinstance(address, tuple) and len(address) >= 2 and _tcp_allowed(*address[:2])

    def guarded_connect(sock, address):
        if not allowed(sock, address):
            reject()
        return connect(sock, address)

    def guarded_connect_ex(sock, address):
        if not allowed(sock, address):
            reject()
        return connect_ex(sock, address)

    def guarded_resolve(host, port, *args, **kwargs):
        if not _tcp_allowed(host, port):
            reject()
        return resolve(host, port, *args, **kwargs)

    nested = bool(_blocked)
    blocked = [0]
    _blocked.append(blocked)
    try:
        if nested:
            yield
        else:
            with patch.object(socket.socket, 'connect', guarded_connect), \
                    patch.object(socket.socket, 'connect_ex', guarded_connect_ex), \
                    patch.object(socket, 'getaddrinfo', guarded_resolve):
                yield
    finally:
        _blocked.pop()
        if blocked[0]:
            raise AssertionError(f'Test attempted {blocked[0]} undeclared network connections; fix its fixture')
