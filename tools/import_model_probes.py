"""Persist an explicitly completed host probe journal; never calls an online provider."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop')]
from skyra_coding_service.postgres import Database,private_dsn
from skyra_coding_service.model_probes import ProbeStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.plan.stat().st_size>16384 or args.report.stat().st_size>65536:raise ValueError('Bounded probe files required')
    root=Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'
    actor=next(c['actor'] for c in json.loads((root/'auth.json').read_text(encoding='utf-8')) if c['role']=='controller')
    count=ProbeStore(Database(private_dsn(root))).import_report(actor,args.plan.read_bytes(),json.loads(args.report.read_text(encoding='utf-8')))
    print(json.dumps({'recorded_probe_observations':count,'provider_calls':0,'raw_responses_stored':False}))


if __name__=='__main__':
    try:main()
    except Exception:
        print('Probe import failed; private diagnostics withheld.',file=sys.stderr);raise SystemExit(1)
