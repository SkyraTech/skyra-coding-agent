"""Explicit read-only official discovery: sends API key headers, never prompts or project source."""
import json
import argparse
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop')]
from bootstrap import protect
from skyra_coding_service.postgres import Database,private_dsn
from skyra_coding_service.credentials import CredentialVault
from skyra_coding_service.provider_catalog import ProviderCatalogue
from skyra_coding_service.model_catalog import ModelCatalogue,DiscoveryFailed


def main():
    parser=argparse.ArgumentParser(description='Refresh official model metadata; sends no inference prompts.')
    parser.add_argument('--provider',choices=['gemini','groq','nvidia'])
    args=parser.parse_args()
    root=Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'
    actor=next(c['actor'] for c in json.loads((root/'auth.json').read_text(encoding='utf-8')) if c['role']=='controller')
    db=Database(private_dsn(root));models=ModelCatalogue(db,CredentialVault(db,protect))
    results={};failed=False
    for provider in ProviderCatalogue(db).list(actor):
        if provider['provider_code'] not in {'gemini','groq','nvidia'} or (args.provider and provider['provider_code']!=args.provider):continue
        try:results[provider['provider_code']]={'status':'discovered','models':models.refresh(actor,provider)}
        except DiscoveryFailed as error:results[provider['provider_code']]={'status':str(error)};failed=True
        except Exception:results[provider['provider_code']]={'status':'unavailable; prior catalogue retained'};failed=True
    print(json.dumps({'official_model_discovery':results,'inference_calls':0,'project_files_sent':0}))
    return int(failed)


if __name__=='__main__':raise SystemExit(main())
