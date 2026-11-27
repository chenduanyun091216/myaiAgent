"""Build an installable source bundle from the current checkout."""
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP_DIRS = {'agent', 'client', 'common_tools', 'models', 'runtime', 'static', 'templates', 'utils', 'views'}
FILES = {
    'README.md', 'requirements.txt', 'config.py', 'start.sh', 'run.py', 'wsgi.py',
    'dockerfile', 'dockerfile.deps', 'build_docker.sh', 'run_docker.sh', 'gunicorn.conf.py',
    'client/chroma_telemetry.py', '.env.example', '.dockerignore', 'scripts/init_database.py', 'scripts/prune_docker_venv.py',
    'scripts/package_agent_studio_local_extension.py', 'docs/migration/installation.md',
    'docs/migration/business-sources.md', 'runtime/local_main.py', 'runtime/install_configuration.py',
}


def build():
    tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    files = set(FILES)
    for name in filter(None, tracked):
        path = Path(name)
        if (path.parts[0] in APP_DIRS or path.match('docs/*.md') and len(path.parts) == 2
                or name.startswith('docs/third-party/')):
            if (ROOT / path).is_file():
                files.add(name)
    out = ROOT / 'dist'
    out.mkdir(exist_ok=True)
    target = out / 'MyAIAgent-source.tar.gz'
    with tempfile.TemporaryDirectory(dir=out) as staging:
        tmp = Path(staging) / target.name
        with tarfile.open(tmp, mode='w:gz') as archive:
            for name in sorted(files):
                path = ROOT / name
                if not path.is_file() or path.resolve() != path:
                    raise ValueError(f'交付文件缺失或为链接：{name}')
                archive.add(path, arcname='MyAIAgent/' + name, recursive=False)
        os.replace(tmp, target)
    print(target)


if __name__ == '__main__':
    build()
