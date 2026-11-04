"""Bounded official model-list discovery. No inference, prompts, files or automatic key rotation."""
from datetime import datetime,timezone
import json
import re
import urllib.request
import urllib.error
from urllib.parse import urlencode

OFFICIAL={
    'gemini':('https://generativelanguage.googleapis.com/v1beta','gemini_generate_content'),
    'groq':('https://api.groq.com/openai/v1','openai_chat_completions'),
    'nvidia':('https://integrate.api.nvidia.com/v1','openai_chat_completions'),
}
NVIDIA_DOC_URL='https://docs.api.nvidia.com/nim/reference/llm-apis'
# Coding shortlist only; live model-list membership is still required. No latency/free-tier claims.
NVIDIA_CODING_MODELS={
    'moonshotai/kimi-k2.6',
    'z-ai/glm-5.3',
    'z-ai/glm-5.3-flash',
    'deepseek-ai/deepseek-v4.1-flash',
    'nvidia/nemotron-3-super-120b-a12b',
    'nvidia/nemotron-3-ultra-550b-a55b',
    'nvidia/nemotron-3.5-lightning-30b-a3b',
}
# Reviewed against the official Groq models page on this date, not refreshed by API discovery.
GROQ_DOC_DATE='2026-10-26'
GROQ_DOC_URL='https://console.groq.com/docs/models'
GROQ_PROFILES={
    'openai/gpt-oss-20b':(1000,65536,True),
    'openai/gpt-oss-120b':(500,65536,True),
    'llama-3.1-8b-instant':(560,131072,None),
    'llama-3.3-70b-versatile':(280,32768,None),
}


class DiscoveryFailed(RuntimeError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def official_get(url,headers):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        with opener.open(urllib.request.Request(url,headers={**headers,'User-Agent':'SkyraCode/0.1 model-catalogue','Accept':'application/json'}),timeout=12) as response:
            raw=response.read(2_000_001)
        if len(raw)>2_000_000:raise ValueError()
        result=json.loads(raw)
        if not isinstance(result,dict):raise ValueError()
        return result
    except urllib.error.HTTPError as error:
        raise DiscoveryFailed(f'Official provider returned HTTP {error.code}; catalogue retained') from None
    except Exception:
        raise DiscoveryFailed('Official model discovery failed; existing catalogue retained') from None


def limit(value):
    return value if type(value) is int and 0<value<=9007199254740991 else None


def discover(code,secret,get=official_get):
    if code not in OFFICIAL:raise DiscoveryFailed('Unsupported discovery provider')
    rows=[];seen=set();token=None
    for page in range(5):
        endpoint=OFFICIAL[code][0]+'/models'
        if code=='gemini':endpoint+='?'+urlencode({'pageSize':1000,**({'pageToken':token} if token else {})})
        headers={'x-goog-api-key':secret} if code=='gemini' else {'Authorization':'Bearer '+secret}
        data=get(endpoint,headers)
        items=data.get('models' if code=='gemini' else 'data')
        if not isinstance(items,list) or len(items)>1000:raise DiscoveryFailed('Invalid model list')
        for item in items:
            if not isinstance(item,dict):raise DiscoveryFailed('Invalid model entry')
            model=item.get('name' if code=='gemini' else 'id')
            if not isinstance(model,str):raise DiscoveryFailed('Invalid model identity')
            model=model.removeprefix('models/') if code=='gemini' else model
            if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9./:_-]{0,159}',model):raise DiscoveryFailed('Invalid model identity')
            if code=='gemini':
                if ('generateContent' not in item.get('supportedGenerationMethods',[]) or not model.startswith('gemini-')
                    or not any(part in model.lower() for part in ('flash','pro','argon'))
                    or any(part in model.lower() for part in ('image','tts','audio','live','robotic','banana','transcrib','computer-use','customtools','omni'))):continue
            elif code=='groq' and (model not in GROQ_PROFILES or item.get('active') is False):continue
            elif code=='nvidia' and (model not in NVIDIA_CODING_MODELS or item.get('active') is False):continue
            if model in seen:continue
            seen.add(model)
            profile=GROQ_PROFILES.get(model) if code=='groq' else None
            rows.append(dict(model_code=model,display_name=str(item.get('displayName') or model)[:200],
                input_token_limit=limit(item.get('inputTokenLimit' if code=='gemini' else 'context_window')),
                output_token_limit=limit(item.get('outputTokenLimit' if code=='gemini' else 'max_completion_tokens')) or (profile[1] if profile else None),
                supports_reasoning=item.get('thinking') if code=='gemini' and type(item.get('thinking')) is bool else profile[2] if profile else None,
                published_tokens_per_second=profile[0] if profile else None,
                documentation_url=NVIDIA_DOC_URL if code=='nvidia' else GROQ_DOC_URL if profile else 'https://ai.google.dev/api/models',
                documentation_verified_at=GROQ_DOC_DATE if profile else None,
                metadata_source='provider_api+reviewed_docs' if profile else 'provider_api'))
        token=data.get('nextPageToken') if code=='gemini' else None
        if not token:return rows
        if not isinstance(token,str) or len(token)>4096:raise DiscoveryFailed('Invalid pagination token')
    raise DiscoveryFailed('Model discovery page limit exceeded; catalogue retained')


class ModelCatalogue:
    def __init__(self,database,vault):self.database,self.vault=database,vault

    def refresh(self,actor,provider,get=official_get):
        code=provider['provider_code']
        if code not in OFFICIAL or (provider['base_url'],provider['adapter_key'])!=OFFICIAL[code] or not provider['is_enabled']:
            raise DiscoveryFailed('Enabled official provider configuration required')
        slots=[s for s in self.vault.statuses(actor) if s['provider_id']==provider['provider_id'] and s['is_enabled']]
        if not slots:raise DiscoveryFailed('No enabled protected key configured')
        # One selected key; no fallback across keys to evade quota or permission failures.
        secret=self.vault.read(actor,provider['provider_id'],sorted(slots,key=lambda s:s['key_slot'])[0]['key_slot'])
        with self.database.transaction() as db:
            request=db.execute('''UPDATE skyra_code.model_providers SET model_discovery_sequence=model_discovery_sequence+1
                WHERE owner_actor=%s AND provider_id=%s AND revision=%s AND is_enabled RETURNING model_discovery_sequence''',
                (actor,provider['provider_id'],provider['revision'])).fetchone()
            if request is None:raise DiscoveryFailed('Provider changed before discovery')
        observed=datetime.now(timezone.utc)
        rows=discover(code,secret,get)
        with self.database.transaction() as db:
            current=db.execute('SELECT * FROM skyra_code.model_providers WHERE owner_actor=%s AND provider_id=%s FOR UPDATE',
                               (actor,provider['provider_id'])).fetchone()
            if (not current or current['revision']!=provider['revision'] or not current['is_enabled']
                or current['model_discovery_sequence']!=request['model_discovery_sequence']):
                raise DiscoveryFailed('Provider changed during discovery')
            newer=db.execute('SELECT 1 FROM skyra_code.provider_models WHERE provider_id=%s AND discovered_at>%s LIMIT 1',
                             (provider['provider_id'],observed)).fetchone()
            if newer:raise DiscoveryFailed('A newer discovery already completed')
            db.execute('UPDATE skyra_code.provider_models SET is_available=false,updated_at=clock_timestamp() WHERE provider_id=%s',(provider['provider_id'],))
            for row in rows:
                db.execute('''INSERT INTO skyra_code.provider_models(provider_id,model_code,display_name,input_token_limit,
                    output_token_limit,supports_reasoning,published_tokens_per_second,documentation_url,documentation_verified_at,
                    metadata_source,discovered_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT(provider_id,model_code) DO UPDATE SET display_name=EXCLUDED.display_name,
                    input_token_limit=EXCLUDED.input_token_limit,output_token_limit=EXCLUDED.output_token_limit,
                    supports_reasoning=EXCLUDED.supports_reasoning,published_tokens_per_second=EXCLUDED.published_tokens_per_second,
                    documentation_url=EXCLUDED.documentation_url,documentation_verified_at=EXCLUDED.documentation_verified_at,
                    metadata_source=EXCLUDED.metadata_source,discovered_at=EXCLUDED.discovered_at,is_available=true,updated_at=clock_timestamp()''',
                    (provider['provider_id'],*(row[k] for k in ('model_code','display_name','input_token_limit','output_token_limit',
                     'supports_reasoning','published_tokens_per_second','documentation_url','documentation_verified_at','metadata_source')),observed))
        return len(rows)

    def list(self,actor):
        with self.database.transaction() as db:
            result=[]
            for row in db.execute('''SELECT m.*,p.provider_code,p.display_name AS provider_name,probe.summary AS probe_summary FROM skyra_code.provider_models m
                JOIN skyra_code.model_providers p USING(provider_id)
                LEFT JOIN LATERAL (SELECT jsonb_build_object('probe_kind',o.probe_kind,'state',o.state,
                    'elapsed_client_ms',o.elapsed_client_ms,'observed_at',o.observed_at,'error_code',o.error_code) AS summary
                    FROM skyra_code.model_probe_observations o WHERE o.owner_actor=p.owner_actor AND o.model_id=m.model_id
                    ORDER BY o.observed_at DESC,o.observation_id DESC LIMIT 1) probe ON true
                WHERE p.owner_actor=%s AND p.is_enabled AND m.is_available
                ORDER BY p.provider_code,m.model_code LIMIT 1000''',(actor,)):
                result.append({k:(str(row[k]) if k in {'model_id','provider_id'} else row[k].isoformat() if k in {'discovered_at','documentation_verified_at'} and row[k] else row[k])
                    for k in ('model_id','provider_id','provider_code','provider_name','model_code','display_name','input_token_limit',
                              'output_token_limit','supports_reasoning','published_tokens_per_second','documentation_url','documentation_verified_at','discovered_at','metadata_source','probe_summary')})
            return result
