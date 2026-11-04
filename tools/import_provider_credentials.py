"""Explicitly import existing Jarvis key slots into the local encrypted database vault."""
import json
import argparse
import os
from pathlib import Path
import re
import sys
from uuid import uuid5, NAMESPACE_URL

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop')]
from bootstrap import protect
from dotenv import dotenv_values
from skyra_coding_service.postgres import Database,private_dsn
from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider
from skyra_coding_service.credentials import CredentialVault


def main():
    parser=argparse.ArgumentParser(description='Import local API keys into the Windows-encrypted PostgreSQL vault; never print values.')
    parser.add_argument('--provider',choices=['gemini','groq','nvidia'])
    parser.add_argument('--env-file',type=Path)
    args=parser.parse_args()
    root=Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'
    credentials=json.loads((root/'auth.json').read_text(encoding='utf-8'))
    actor=next(c['actor'] for c in credentials if c['role']=='controller')
    db=Database(private_dsn(root));repo=ProviderCatalogue(db);vault=CredentialVault(db,protect)
    definitions=[('gemini','Google Gemini','gemini_generate_content','https://generativelanguage.googleapis.com/v1beta'),
                 ('groq','Groq','openai_chat_completions','https://api.groq.com/openai/v1'),
                 ('nvidia','NVIDIA NIM','openai_chat_completions','https://integrate.api.nvidia.com/v1')]
    counts={}
    for code,name,adapter,url in definitions:
        if args.provider and code!=args.provider:continue
        source=dotenv_values(args.env_file or (ROOT/'.env' if code=='nvidia' else ROOT.parent/'skyra-jarvis/.env'))
        slots=[(k,v) for k,v in source.items() if re.fullmatch(code.upper()+r'_API_KEY(?:_[0-9]+)?',k) and v]
        if code=='nvidia' and source.get('nvidia_key'):
            if slots:raise ValueError('Ambiguous NVIDIA keys; use one primary assignment')
            slots=[('NVIDIA_API_KEY_1',source['nvidia_key'])]
        if not slots:
            if args.provider:raise ValueError('No configured key found for selected provider')
            continue
        if code=='nvidia' and any(not secret.startswith('nvapi-') for _,secret in slots):
            raise ValueError('Expected a NVIDIA API key; secret not displayed')
        rows=repo.list(actor);provider=next((p for p in rows if p['provider_code']==code),None)
        if provider is None:
            provider=repo.mutate(actor,CreateProvider(provider_code=code,display_name=name,adapter_key=adapter,
                base_url=url,is_enabled=True,request_id=str(uuid5(NAMESPACE_URL,'skyra-code:'+actor+':'+code))))['provider']
        if provider['base_url']!=url or provider['adapter_key']!=adapter:raise ValueError('Provider endpoint differs from reviewed official configuration')
        if len(slots)>32:raise ValueError('Too many configured key slots')
        for slot,secret in slots:
            vault.store(actor,provider['provider_id'],slot,secret)
            if vault.read(actor,provider['provider_id'],slot)!=secret:raise ValueError('Credential verification failed')
        counts[code]=len(slots)
    print(json.dumps({'encrypted_key_slots_verified':counts,'plaintext_keys_returned':False}))


if __name__=='__main__':
    try:main()
    except Exception:
        print('Credential import failed; sensitive diagnostics withheld.',file=sys.stderr);raise SystemExit(1)
