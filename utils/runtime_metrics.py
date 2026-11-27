"""On-demand resource snapshots; no Docker socket or background sampler."""
import os
from pathlib import Path
import subprocess
import time


def _values(path):
    return dict(line.split() for line in path.read_text().splitlines())


def _read_cgroup(cpu_root, version, memory_root=None):
    memory_root = memory_root or cpu_root
    if version == 2:
        cpu = int(_values(cpu_root / 'cpu.stat')['usage_usec']) / 1_000_000
        used = int((memory_root / 'memory.current').read_text())
        limit = (memory_root / 'memory.max').read_text().strip()
        cache_key = 'inactive_file'
    else:
        cpu = int((cpu_root / 'cpuacct.usage').read_text()) / 1_000_000_000
        used = int((memory_root / 'memory.usage_in_bytes').read_text())
        limit = (memory_root / 'memory.limit_in_bytes').read_text().strip()
        cache_key = 'total_inactive_file'
    cache = int(_values(memory_root / 'memory.stat').get(cache_key, 0))
    limit = None if limit == 'max' or int(limit) >= 2 ** 60 else int(limit)
    return {'scope': 'container', 'source': str(cpu_root), 'cpu_seconds': cpu,
            'memory_bytes': max(0, used - cache), 'memory_limit_bytes': limit}


def _cgroup_roots():
    """Resolve controller mounts, including cgroup namespace-relative paths."""
    groups = {}
    for line in Path('/proc/self/cgroup').read_text().splitlines():
        _, controllers, path = line.split(':', 2)
        for controller in controllers.split(','):
            groups[controller] = path
    roots = {}
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        before, after = line.split(' - ', 1)
        fields, filesystem = before.split(), after.split()
        if filesystem[0] not in ('cgroup', 'cgroup2'):
            continue
        controllers = [''] if filesystem[0] == 'cgroup2' else filesystem[2].split(',')
        for controller in controllers:
            if controller not in groups:
                continue
            group, mount_root = groups[controller], fields[3]
            if group == '/':
                relative = ''
            elif mount_root == '/':
                relative = group.lstrip('/')
            elif group == mount_root or group.startswith(mount_root + '/'):
                relative = group[len(mount_root):].lstrip('/')
            else:
                continue
            roots[controller] = Path(fields[4].replace('\\040', ' ')) / relative
    return roots


def _read_processes():
    # ps is available on macOS/Linux; never request command arguments or secrets.
    output = subprocess.check_output(['ps', '-axo', 'pid=,ppid=,rss=,time=,comm='],
                                     text=True, timeout=1)
    rows = {}
    for line in output.splitlines():
        pid, parent, rss, cpu, command = line.split(None, 4)
        days, _, clock = cpu.rpartition('-')
        seconds = 0.0
        for part in clock.split(':'):
            seconds = seconds * 60 + float(part)
        rows[int(pid)] = (int(parent), int(rss) * 1024, seconds + int(days or 0) * 86400, command)
    root = os.getpid()
    # Gunicorn workers must report the same master tree, not a random worker.
    while root in rows and rows[root][0] in rows and 'gunicorn' in rows[rows[root][0]][3].lower():
        root = rows[root][0]
    selected = {root}
    while True:
        children = {pid for pid, row in rows.items() if row[0] in selected}
        if children <= selected:
            break
        selected.update(children)
    return {'scope': 'application', 'source': str(root),
            'cpu_seconds': sum(rows[pid][2] for pid in selected if pid in rows),
            'memory_bytes': sum(rows[pid][1] for pid in selected if pid in rows),
            'memory_limit_bytes': None}


def _collect():
    if Path('/.dockerenv').exists() or Path('/run/.containerenv').exists():
        roots = _cgroup_roots()
        if '' in roots:
            return _read_cgroup(roots[''], 2)
        return _read_cgroup(roots['cpuacct'], 1, roots['memory'])
    return _read_processes()


def read_runtime_metrics():
    try:
        data = _collect()
        return {'available': True, **data, 'sampled_at': time.monotonic()}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return {'available': False}
