"""Apply only reviewed Skyra Code migrations using a private DPAPI connection."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'services/coding/src'), str(ROOT.parent / 'skyra-jarvis/apps/desktop')]
from skyra_coding_service.postgres import Database, private_dsn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, default=Path(os.environ['LOCALAPPDATA']) / 'SkyraTech/CodingAgent/Workbench')
    args = parser.parse_args()
    try:
        count = Database(private_dsn(args.state)).migrate()
    except Exception:
        print('Migration failed; private connection details withheld.', file=sys.stderr)
        return 1
    print(f'Skyra Code PostgreSQL migrations verified: {count}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
