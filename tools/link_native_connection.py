"""Link an existing Windows-protected controller connection without decrypting it.

No service call, permission grant, model execution or production configuration edit.
Run explicitly with --source pointing to the owner's existing private desktop JSON.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import tempfile


def link(source, destination, *, replace=False):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or destination.name != 'connection.json':
        raise ValueError('Use a separate coding connection.json destination')
    with source.open('rb') as file:
        raw = file.read(16385)
    if len(raw) > 16384:
        raise ValueError('Protected configuration exceeds limit')
    config = json.loads(raw)
    if (not isinstance(config, dict) or type(config.get('port')) is not int
            or not 1024 <= config['port'] <= 65535
            or not isinstance(config.get('controller_token_dpapi'), str)):
        raise ValueError('Protected controller configuration required')
    wrapped = config['controller_token_dpapi']
    decoded = base64.b64decode(wrapped, validate=True)
    if not 1 <= len(decoded) <= 8192:
        raise ValueError('Bounded protected credential required')
    payload = json.dumps({'port': config['port'], 'controller_token_dpapi': wrapped}, indent=2).encode()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not replace:
        # Exclusive creation never overwrites an existing connection.
        with destination.open('xb') as file:
            file.write(payload)
        return
    descriptor, temporary = tempfile.mkstemp(prefix='.connection-', suffix='.tmp', dir=destination.parent)
    try:
        with os.fdopen(descriptor, 'wb') as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--replace', action='store_true')
    args = parser.parse_args()
    if args.destination is None:
        if os.name != 'nt' or not os.environ.get('LOCALAPPDATA'):
            raise SystemExit('Specify an explicit destination or run on Windows.')
        args.destination = Path(os.environ['LOCALAPPDATA']) / 'SkyraTech/CodingAgent/connection.json'
    try:
        link(args.source, args.destination, replace=args.replace)
    except (ValueError, OSError):
        raise SystemExit('Connection was not linked. Check the protected source, separate destination and overwrite setting.') from None
    print('Native connection linked. Restart Skyra Code. No coding connection or execution permission was approved.')


if __name__ == '__main__': main()
