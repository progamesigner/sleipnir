"""Manage Sleipnir's agents, recovery hooks and health probes."""
import os
import sys

WRAPPED = {'agy'}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        name = os.path.basename(sys.argv[0])
        if name in WRAPPED:
            import hermod
            return hermod.exec_agent([name, *args])
        if args and args[0] == 'hermod':
            import hermod
            return hermod.main(args[1:])
        if args and args[0] == 'healthcheck':
            import healthcheck
            return healthcheck.main(args[1:])
        if args and args[0] == 'agent':
            import agent
            return agent.main(args[1:])
        print('usage: sleipnir {agent|hermod|healthcheck} ...', file=sys.stderr)
        return 0 if args in (['--help'], ['-h']) else 2
    except (OSError, RuntimeError, ValueError) as error:
        print(f'sleipnir: {error}', file=sys.stderr)
        return 1
