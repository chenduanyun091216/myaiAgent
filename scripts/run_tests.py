"""Run the repository's unittest, function-style, and JavaScript regressions."""

import argparse
import asyncio
import importlib.util
import inspect
import os
import subprocess
import sys
import traceback
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = ROOT / "test"
DOCKER_SCRIPT_TEST = TEST_DIR / "deployment" / "build_docker_test.py"
sys.path.insert(0, str(ROOT))


def run(command, timeout=120):
    print("+", " ".join(str(item) for item in command), flush=True)
    try:
        return subprocess.run(command, cwd=ROOT, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        print(f"TIMEOUT ({timeout}s): {' '.join(command)}", flush=True)
        return 'timeout'


def run_function_tests(path, module=None):
    # Some historical tests prepend TEST_DIR to sys.path; bind the package first.
    importlib.import_module("test")
    if module is None:
        module_name = f"myai_function_tests_{path.stem}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    tests = [
        value
        for name, value in sorted(vars(module).items())
        if name.startswith("test_")
        and callable(value)
        and getattr(value, "__module__", None) == module.__name__
        and not inspect.signature(value).parameters
    ]
    skipped = failed = 0
    for test in tests:
        try:
            result = test()
            if inspect.isawaitable(result):
                asyncio.run(result)
        except unittest.SkipTest as exc:
            skipped += 1
            print(f"SKIP {path.name}:{test.__name__}: {exc}")
        except Exception:
            failed += 1
            print(f"FAIL {path.name}:{test.__name__}", flush=True)
            traceback.print_exc()
    print(f"RESULT {path.name}: {len(tests) - skipped - failed} function tests passed, {failed} failed, {skipped} skipped")
    return int(bool(failed))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--functions", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--module", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=int, default=120, help="maximum seconds per test file")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error('--timeout must be positive')
    if args.module:
        from test.storage.network_guard import network_guard

        path = args.module.resolve()
        name = '.'.join(path.relative_to(ROOT).with_suffix('').parts)
        with network_guard():
            module = importlib.import_module(name)
            suite = unittest.defaultTestLoader.loadTestsFromModule(module)
            result = unittest.TextTestRunner().run(suite) if suite.countTestCases() else None
            function_status = run_function_tests(path, module)
            return function_status or int(result is not None and not result.wasSuccessful())
    if args.functions:
        if args.functions.resolve() == DOCKER_SCRIPT_TEST:
            print("SKIP build_docker_test.py: excluded from the non-Docker regression run")
            return
        from test.storage.network_guard import network_guard

        with network_guard():
            return run_function_tests(args.functions.resolve())

    python = sys.executable
    os.environ["MYAI_SKIP_DOCKER_SCRIPT_TESTS"] = "1"
    failures = []
    passed = 0

    def check(command):
        nonlocal passed
        status = run(command, timeout=args.timeout)
        if status:
            failures.append((status, ' '.join(command)))
        else:
            passed += 1

    runner = str(Path(__file__).resolve())
    check([python, "-m", "compileall", "-q", "run.py", "wsgi.py", "config.py", "gunicorn.conf.py", "client", "views", "models", "agent", "utils", "common_tools", "scripts", "test"])
    for path in sorted(TEST_DIR.rglob("*test*.py")):
        if path == DOCKER_SCRIPT_TEST:
            print("SKIP build_docker_test.py: excluded from the non-Docker regression run")
            continue
        check([python, runner, "--module", str(path)])
    for path in sorted((ROOT / "static" / "manager").rglob("*.js")):
        if "vendor" not in path.parts:
            check(["node", "--check", str(path.relative_to(ROOT))])
    for path in sorted(TEST_DIR.rglob("*test*.js")):
        check(["node", str(path.relative_to(ROOT))])
    print(f'REGRESSION RESULTS: {passed} commands passed, {len(failures)} failed')
    for status, command in failures:
        print(f'FAIL ({status}): {command}')
    if failures:
        return 1
    print("ALL REGRESSION TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
