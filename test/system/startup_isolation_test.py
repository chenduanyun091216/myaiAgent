import unittest
from unittest.mock import patch

import run
from views.health_view import component_health


class StartupIsolationTest(unittest.TestCase):
    def setUp(self):
        self.saved = dict(run._startup_components)
        run._startup_components.clear()
        self.addCleanup(self.restore)

    def restore(self):
        run._startup_components.clear()
        run._startup_components.update(self.saved)

    def test_failure_does_not_block_next_component_and_recovery_updates_status(self):
        with patch('run.logger.exception'):
            self.assertFalse(run._start_optional('notifications', lambda: 1 / 0))
        self.assertTrue(run._start_optional('other', lambda: None))
        self.assertEqual(component_health()['status'], 'degraded')
        self.assertTrue(run._start_optional('notifications', lambda: None))
        self.assertEqual(component_health()['status'], 'ready')

    def test_false_result_is_not_reported_as_ready(self):
        with patch('run.logger.exception'):
            self.assertFalse(run._start_optional('warmup', lambda: False))
        self.assertEqual(run._startup_components['warmup'], 'degraded')

    def test_shutdown_signals_are_not_swallowed(self):
        with self.assertRaises(SystemExit):
            run._start_optional('stop', lambda: (_ for _ in ()).throw(SystemExit()))
