"""Check local services without depending on external peers."""
import json
import os
import re
import socket
import subprocess
import sys


def fail(message):
    raise RuntimeError(message)


def check_service(name):
    try:
        result = subprocess.run(['/usr/bin/timeout', '--kill-after=1s', '1s',
                                 '/command/s6-svstat', '-o', 'up', '/run/service/' + name],
                                capture_output=True, text=True)
    except OSError:
        fail(name + ' supervisor check failed')
    if result.returncode:
        fail(name + ' supervisor check failed')
    if result.stdout.strip() != 'true':
        fail(name + ' is down')


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in ('live', 'ready'):
        print('usage: sleipnir healthcheck live|ready', file=sys.stderr)
        return 2
    try:
        for name, key, default in (('herdr', 'HERDR', '1'), ('herdr-core', 'HERDR_CORE', '1'),
                                   ('moshi', 'MOSHI', '1'), ('osewa', 'OSEWA', '1'),
                                   ('tailscaled', 'TAILSCALE', '0')):
            if os.environ.get('SLEIPNIR_ENABLE_' + key, default) != '1':
                continue
            if args[0] == 'live' and name in ('moshi', 'osewa'):
                continue
            check_service(name)
            if name == 'moshi':
                host, _, port = os.environ.get('MOSHI_LISTEN', '0.0.0.0:24544').rpartition(':')
                host = host.strip('[]')
                host = {'': '127.0.0.1', '0.0.0.0': '127.0.0.1', '::': '::1'}.get(host, host)
                if not re.fullmatch(r'[0-9]{1,5}', port) or not 0 < int(port) <= 65535:
                    fail('invalid Moshi port')
                try:
                    with socket.create_connection((host, int(port)), timeout=2):
                        pass
                except OSError:
                    fail('Moshi listener is unavailable')
            if name == 'tailscaled':
                result = subprocess.run(['/usr/bin/curl', '-q', '--silent', '--show-error', '--fail',
                                         '--noproxy', '*', '--max-time', '3', '--unix-socket',
                                         '/run/tailscale/tailscaled.sock',
                                         'http://local-tailscaled.sock/localapi/v0/status?peers=false'],
                                        capture_output=True, text=True)
                if result.returncode:
                    fail('Tailscale LocalAPI is unavailable')
                try:
                    status = json.loads(result.stdout)
                except ValueError:
                    fail('invalid Tailscale status')
                if not isinstance(status, dict) or not isinstance(status.get('BackendState'), str):
                    fail('invalid Tailscale status')
                if args[0] == 'ready' and (status['BackendState'] != 'Running' or
                        not isinstance(status.get('TailscaleIPs'), list) or not status['TailscaleIPs']):
                    fail('Tailscale is not ready')
        return 0
    except (OSError, RuntimeError) as error:
        print(f'sleipnir healthcheck: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
