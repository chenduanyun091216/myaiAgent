import os
from pathlib import Path
import re
import subprocess
import sys
import textwrap
import unittest


class OpenCVResizeTest(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix', 'Native resize guard uses POSIX memory protection')
    def test_three_channel_near_identity_resize_does_not_read_past_input(self):
        # A guard page makes the ARM KleidiCV regression deterministic instead
        # of depending on whether malloc happens to map memory after the image.
        script = textwrap.dedent('''
            import ctypes
            import mmap
            import resource
            import cv2
            import numpy as np

            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            shape = (2598, 1736, 3)
            size = int(np.prod(shape))
            page = mmap.PAGESIZE
            boundary = ((size + page - 1) // page) * page
            memory = mmap.mmap(-1, boundary + page)
            image = np.ndarray(shape, dtype=np.uint8, buffer=memory, offset=boundary-size)
            image.fill(0)
            address = ctypes.addressof(ctypes.c_char.from_buffer(memory)) + boundary
            libc = ctypes.CDLL(None, use_errno=True)
            assert libc.mprotect(ctypes.c_void_p(address), ctypes.c_size_t(page), 0) == 0
            for height in (2584, 2586, 2588, 2590, 2592, 2594, 2596, 2598, 2600):
                result = cv2.resize(image, (1728, height), interpolation=cv2.INTER_LINEAR)
                assert result.shape == (height, 1728, 3)
                assert not result.any()
            print('PASS guarded resize', cv2.__version__)
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script], capture_output=True, text=True,
            env={**os.environ, 'PYTHONFAULTHANDLER': '1'}, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS guarded resize', result.stdout)

    def test_dependency_build_keeps_the_required_opencv_version(self):
        root = Path(__file__).resolve().parents[2]
        pattern = r'opencv-python-headless==([\d.]+)'
        required = re.search(pattern, (root / 'requirements.txt').read_text()).group(1)
        installed = re.search(pattern, (root / 'dockerfile.deps').read_text()).group(1)
        self.assertEqual(installed, required)


if __name__ == '__main__':
    unittest.main()
