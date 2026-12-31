"""Install agent updates on a volume without changing the image's copies."""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

ROOT = Path('/usr/local/agent-cli')
PACKAGES = {'claude': '@anthropic-ai/claude-code', 'codex': '@openai/codex'}
IMAGE = {'agy': 'antigravity-cli', 'claude': 'claude-code', 'codex': 'codex',
         'copilot': 'copilot-cli', 'opencode': 'opencode'}


def fetch(url):
    with urllib.request.urlopen(url, timeout=300) as response:
        return response.read()


def metadata(url):
    return json.loads(fetch(url))


def npm(package, version='latest'):
    return metadata('https://registry.npmjs.org/' + urllib.parse.quote(package, safe='@') + '/' + version)


def architecture():
    machine = platform.machine()
    if machine not in ('x86_64', 'aarch64'):
        raise ValueError('unsupported architecture: ' + machine)
    return 'amd64' if machine == 'x86_64' else 'arm64'


def release(name):
    arch = architecture()
    if name in PACKAGES:
        data = npm(PACKAGES[name])
        return data['version'], None, None
    if name == 'agy':
        data = metadata('https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/'
                        f'manifests/linux_{arch}.json')
        digest = data['sha512']
        if not re.fullmatch(r'[0-9a-fA-F]{128}', digest):
            raise ValueError('invalid Antigravity SHA512')
        return data['version'].removeprefix('v'), data['url'], digest
    if name == 'copilot':
        data = metadata('https://api.github.com/repos/github/copilot-cli/releases/latest')
        arch = 'x64' if arch == 'amd64' else arch
        return data['tag_name'].removeprefix('v'), (f'https://github.com/github/copilot-cli/releases/'
                f'download/{data["tag_name"]}/copilot-linux-{arch}.tar.gz'), None
    scope = '@opencode'
    try:
        data = metadata('https://opencode.ai/update/api/latest/cli/npm')
        version = data['version'].removeprefix('v')
        scope = data['metadata']['package'].rsplit('/', 1)[0]
    except (OSError, ValueError, KeyError, TypeError):
        version = npm(scope + '/cli')['version']
    arch = 'x64' if arch == 'amd64' else arch
    if arch == 'x64' and 'avx2' not in Path('/proc/cpuinfo').read_text().split():
        arch += '-baseline'
    for candidate in dict.fromkeys((scope, '@opencode-ai')):
        try:
            data = npm(candidate + '/cli-linux-' + arch, version)
            integrity = data['dist']['integrity']
            digest = next(part[7:] for part in integrity.split() if part.startswith('sha512-'))
            digest = base64.b64decode(digest, validate=True).hex()
            if len(digest) != 128:
                raise ValueError('invalid OpenCode SHA512')
            return version, data['dist']['tarball'], digest
        except (OSError, ValueError, KeyError, StopIteration):
            continue
    raise RuntimeError(f'OpenCode {version} is unavailable for linux-{arch}')


def version(path):
    result = subprocess.run([str(path), '--version'], capture_output=True, text=True,
                            check=True, timeout=30)
    text = result.stdout.strip() or result.stderr.strip()
    if not text:
        raise ValueError(f'{path} returned an empty version')
    return text


def matches(output, expected):
    return re.search(r'(?<![\w.])v?' + re.escape(expected) + r'(?!\w|\.\w)', output) is not None


def active(name):
    launcher = Path('/usr/local/bin/sleipnir').resolve()
    for directory in os.environ.get('PATH', '').split(os.pathsep):
        path = Path(directory or '.') / name
        if path.is_file() and os.access(path, os.X_OK) and path.resolve() != launcher:
            return path
    return None


def extract(archive, destination):
    with tarfile.open(archive, 'r:gz') as stream:
        stream.extractall(destination, filter='data')


def install_version(name, target, url, digest, directory):
    if name in PACKAGES:
        subprocess.run(['npm', 'install', '-g', '--prefix', str(directory),
                        PACKAGES[name] + '@' + target], check=True, timeout=300)
        return directory / 'bin' / name
    archive = directory / 'download.tgz'
    archive.write_bytes(fetch(url))
    if digest and hashlib.sha512(archive.read_bytes()).hexdigest() != digest.lower():
        raise ValueError(name + ' SHA512 mismatch')
    extract(archive, directory)
    archive.unlink()
    binary = directory / {'agy': 'antigravity', 'copilot': 'copilot',
                          'opencode': 'package/bin/opencode'}[name]
    binary.chmod(0o755)
    return binary


def update_one(name):
    target, url, digest = release(name)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', target) or target in ('.', '..'):
        raise ValueError('invalid release version')
    link = ROOT / 'bin' / name
    current = active(name)
    with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
        if current and matches(version(current), target):
            print(f'{name}: already at {target}')
            return False
    versions = ROOT / 'versions' / name
    versions.mkdir(parents=True, exist_ok=True)
    previous = link.resolve() if link.is_symlink() else None
    destination = versions / target
    with tempfile.TemporaryDirectory(prefix='.install-', dir=versions) as temporary:
        staging = Path(temporary)
        binary = install_version(name, target, url, digest, staging)
        if not matches(version(binary), target):
            raise ValueError(name + ' version does not match release')
        relative = binary.relative_to(staging)
        if destination.exists():
            if not matches(version(destination / relative), target):
                raise ValueError(name + ' existing version is invalid')
        else:
            os.rename(staging, destination)
        keep = {destination}
        if previous and previous.is_relative_to(versions):
            keep.add(versions / previous.relative_to(versions).parts[0])
        # A running agent starts its helpers from its own version directory.
        running = [os.path.realpath(exe) for exe in Path('/proc').glob('[0-9]*/exe')]
        for old in versions.iterdir():
            if old.is_dir() and old not in keep and old != staging \
                    and not any(exe.startswith(f'{old}/') for exe in running):
                shutil.rmtree(old)
        with tempfile.TemporaryDirectory(prefix='.' + name + '-', dir=ROOT / 'bin') as links:
            temporary_link = Path(links) / name
            temporary_link.symlink_to(destination / relative)
            os.replace(temporary_link, link)
    print(f'{name}: updated to {target}')
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    update = sub.add_parser('update')
    update.add_argument('names', nargs='*')
    sub.add_parser('status')
    reset = sub.add_parser('reset')
    reset.add_argument('names', nargs='+')
    args = parser.parse_args(argv)
    names = getattr(args, 'names', [])
    if (args.command == 'reset' and names == ['all']) or (args.command == 'update' and not names):
        names = list(IMAGE)
    if any(name not in IMAGE for name in names):
        parser.error('unknown agent (choose from ' + ', '.join(IMAGE) + ')')
    if args.command == 'status':
        failed = False
        for name, image in IMAGE.items():
            path = active(name)
            source = ('pvc' if path and path == ROOT / 'bin' / name else
                      'image' if path and path == Path('/usr/local/share') / image / 'bin' / name else 'override')
            try:
                text = version(path) if path else 'not installed'
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                text = str(error)
                failed = True
            print(f'{name}\t{path or "-"}\t{source}\t{text}')
        return int(failed)
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / 'bin').mkdir(exist_ok=True)
    failed, updated = False, False
    with (ROOT / '.update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in dict.fromkeys(names):
            try:
                if args.command == 'reset':
                    link = ROOT / 'bin' / name
                    if link.is_symlink():
                        link.unlink()
                else:
                    updated = update_one(name) or updated
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, tarfile.TarError,
                    subprocess.SubprocessError) as error:
                print(f'sleipnir agent: {name}: {error}', file=sys.stderr)
                failed = True
        if updated:
            try:
                import hermod
                hermod.install()
            except (OSError, ValueError, RuntimeError) as error:
                print(f'sleipnir agent: hermod install: {error}', file=sys.stderr)
                failed = True
    return int(failed)
