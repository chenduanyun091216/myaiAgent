import socket
import unittest
from unittest.mock import Mock, patch

from test.storage.network_guard import network_guard, allow_loopback_port


class NetworkGuardTest(unittest.TestCase):
    def test_caught_network_error_still_fails_the_fixture(self):
        with self.assertRaisesRegex(AssertionError, 'fix its fixture'):
            with network_guard():
                with self.assertRaises(RuntimeError):
                    socket.getaddrinfo('example.invalid', 443)

    def test_nested_guards_keep_explicit_permissions_and_restore_original(self):
        original = socket.socket.connect
        transport = Mock()
        with patch.object(socket.socket, 'connect', transport):
            with network_guard(), allow_loopback_port(12345):
                with network_guard(), socket.socket() as connection:
                    connection.connect(('127.0.0.1', 12345))
            transport.assert_called_once()
        self.assertIs(socket.socket.connect, original)
