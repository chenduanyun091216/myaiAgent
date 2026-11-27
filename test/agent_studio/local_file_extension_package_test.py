import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scripts.package_agent_studio_local_extension import build_package


class LocalFileExtensionPackageTest(unittest.TestCase):
    def test_testing_and_production_packages_have_separate_address_policies(self):
        with tempfile.TemporaryDirectory() as directory:
            testing_path = build_package('testing', Path(directory, 'testing.zip'))
            production_path = build_package('production', Path(directory, 'production.zip'))

            with ZipFile(testing_path) as archive:
                prefix = 'local-file-extension/'
                manifest = json.loads(archive.read(prefix + 'manifest.json'))
                options = archive.read(prefix + 'options.js').decode()
                worker = archive.read(prefix + 'service-worker.js').decode()
                content_script = archive.read(prefix + 'content-script.js').decode()
                self.assertEqual(manifest['version'], '1.0.14')
                self.assertNotIn('notifications', manifest['permissions'] + manifest.get('optional_permissions', []))
                for asset in ('desktop-notifications.js', 'notification-options.js', 'notification.png'):
                    self.assertNotIn(prefix + asset, archive.namelist())
                self.assertIn("case 'fingerprints-read'", worker)
                self.assertIn("case 'fingerprints-write'", worker)
                self.assertIn('http://*/*', manifest['optional_host_permissions'])
                self.assertIn('const ALLOW_CUSTOM_ORIGIN = true;', options)
                self.assertIn('const ALLOW_CUSTOM_ORIGIN = true;', worker)
                self.assertNotIn('injectIntoOpenTabs', options)
                self.assertIn('EXTENSION_CONTEXT_INVALIDATED', content_script)

            with ZipFile(production_path) as archive:
                prefix = 'local-file-extension/'
                manifest = json.loads(archive.read(prefix + 'manifest.json'))
                options = archive.read(prefix + 'options.js').decode()
                options_html = archive.read(prefix + 'options.html').decode()
                worker = archive.read(prefix + 'service-worker.js').decode()
                content_script = archive.read(prefix + 'content-script.js').decode()
                self.assertEqual(manifest['version'], '1.0.14')
                self.assertNotIn('notifications', manifest['permissions'] + manifest.get('optional_permissions', []))
                for asset in ('desktop-notifications.js', 'notification-options.js', 'notification.png'):
                    self.assertNotIn(prefix + asset, archive.namelist())
                self.assertIn("case 'fingerprints-read'", worker)
                self.assertIn("case 'fingerprints-write'", worker)
                self.assertNotIn('optional_host_permissions', manifest)
                self.assertEqual(manifest['content_scripts'][0]['matches'], ['http://25.60.243.179:18080/*'])
                self.assertIn('const ALLOW_CUSTOM_ORIGIN = false;', options)
                self.assertIn('const ALLOW_CUSTOM_ORIGIN = false;', worker)
                self.assertIn('id="fixed-address"', options_html)
                self.assertNotIn('injectIntoOpenTabs', options)
                self.assertIn('EXTENSION_CONTEXT_INVALIDATED', content_script)

    def test_unknown_package_environment_is_rejected(self):
        with self.assertRaises(ValueError):
            build_package('staging')


if __name__ == '__main__':
    unittest.main()
