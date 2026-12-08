"""Immutable catalogue-to-runtime bindings. No implicit task admission or key fallback."""
import hashlib
import json
import re
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,field_validator
from .postgres import CatalogueConflict
from .model_catalog import OFFICIAL


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


class BindingInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    model_id:str
    key_slot:str=Field(pattern=r'^(GEMINI|GROQ|NVIDIA)_API_KEY(?:_[0-9]+)?$',max_length=64)
    max_output_tokens:int=Field(default=4096,ge=256,le=8192)
    timeout_seconds:int=Field(default=90,ge=15,le=120)
    request_id:str

    @field_validator('model_id','request_id')
    @classmethod
    def uuid(cls,value):
        if str(UUID(value))!=value:raise ValueError('Canonical UUID required')
        return value


def public(row):
    return dict(binding_id=str(row['binding_id']),project_id=row['project_id'],
        model_id=str(row['model_id']),provider_code=row['provider_code'],model_code=row['model_code'],
        key_slot=row['key_slot'],max_output_tokens=row['max_output_tokens'],timeout_seconds=row['timeout_seconds'],
        runtime_provider='catalogue_'+row['binding_id'].hex,is_enabled=row['is_enabled'],
        created_at=row['created_at'].isoformat(),request_id=str(row['request_id']),starts_work=False)


class BindingStore:
    def __init__(self,database):self.database=database

    def create(self,actor,project,data):
        fingerprint=digest(data.model_dump(exclude={'request_id'}))
        with self.database.transaction() as db:
            db.execute('SELECT pg_advisory_xact_lock(%s)',(int.from_bytes(hashlib.sha256(('bindings:'+actor).encode()).digest()[:8],'big',signed=True),))
            prior=db.execute('''SELECT b.*,c.key_slot FROM skyra_code.coding_model_bindings b
                JOIN skyra_code.provider_credentials c USING(credential_id)
                WHERE b.owner_actor=%s AND b.project_id=%s AND b.request_id=%s''',(actor,project,data.request_id)).fetchone()
            if prior:
                if prior['request_sha256']!=fingerprint:raise CatalogueConflict('Binding request identity reused')
                return public(prior)
            row=db.execute('''SELECT m.*,p.owner_actor,p.provider_code,p.base_url,p.adapter_key,p.revision AS provider_revision,
                c.credential_id,c.revision AS credential_revision,c.key_slot FROM skyra_code.provider_models m
                JOIN skyra_code.model_providers p USING(provider_id)
                JOIN skyra_code.provider_credentials c ON c.provider_id=p.provider_id
                WHERE p.owner_actor=%s AND m.model_id=%s AND c.key_slot=%s
                AND p.is_enabled AND m.is_available AND c.is_enabled FOR SHARE OF p,m,c''',
                (actor,data.model_id,data.key_slot)).fetchone()
            if (not row or row['provider_code'] not in OFFICIAL
                or (row['base_url'],row['adapter_key'])!=OFFICIAL[row['provider_code']]
                or not re.fullmatch(r'[A-Za-z0-9._/-]{1,128}',row['model_code'])
                or (row['output_token_limit'] is None and row['provider_code']!='nvidia')
                or (row['output_token_limit'] is not None and data.max_output_tokens>row['output_token_limit'])):raise CatalogueConflict('Current official model/key configuration required')
            if db.execute('SELECT count(*) AS n FROM skyra_code.coding_model_bindings WHERE owner_actor=%s',(actor,)).fetchone()['n']>=64:
                raise CatalogueConflict('Binding history limit reached')
            identity=digest([actor,project,str(row['model_id']),row['model_code'],row['provider_code'],
                str(row['credential_id']),row['credential_revision'],row['provider_revision'],data.max_output_tokens,data.timeout_seconds])
            created=db.execute('''INSERT INTO skyra_code.coding_model_bindings(owner_actor,project_id,model_id,credential_id,
                credential_revision,provider_revision,model_code,provider_code,max_output_tokens,timeout_seconds,request_id,request_sha256,binding_sha256)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
                (actor,project,row['model_id'],row['credential_id'],row['credential_revision'],row['provider_revision'],
                 row['model_code'],row['provider_code'],data.max_output_tokens,data.timeout_seconds,data.request_id,fingerprint,identity)).fetchone()
            created['key_slot']=row['key_slot'];return public(created)

    def list(self,actor,project=None):
        with self.database.transaction() as db:
            return [public(row) for row in db.execute('''SELECT b.*,c.key_slot FROM skyra_code.coding_model_bindings b
                JOIN skyra_code.provider_credentials c USING(credential_id)
                WHERE b.owner_actor=%s AND (%s::varchar IS NULL OR b.project_id=%s) ORDER BY b.created_at,b.binding_id LIMIT 64''',(actor,project,project))]

    def checked(self,actor,project,binding_id):
        with self.database.transaction() as db:
            row=db.execute('''SELECT b.*,c.key_slot,p.provider_id,p.base_url,p.adapter_key FROM skyra_code.coding_model_bindings b
                JOIN skyra_code.provider_models m USING(model_id)
                JOIN skyra_code.model_providers p ON p.provider_id=m.provider_id
                JOIN skyra_code.provider_credentials c ON c.credential_id=b.credential_id
                WHERE b.owner_actor=%s AND p.owner_actor=%s AND b.project_id=%s AND b.binding_id=%s
                AND b.is_enabled AND p.is_enabled AND c.is_enabled AND m.is_available
                AND c.provider_id=p.provider_id AND c.revision=b.credential_revision AND p.revision=b.provider_revision
                AND p.provider_code=b.provider_code AND m.model_code=b.model_code
                AND ((m.output_token_limit IS NOT NULL AND b.max_output_tokens<=m.output_token_limit)
                  OR (m.output_token_limit IS NULL AND p.provider_code='nvidia' AND b.max_output_tokens<=8192))''',(actor,actor,project,binding_id)).fetchone()
        if not row or (row['base_url'],row['adapter_key'])!=OFFICIAL.get(row['provider_code']):
            raise ValueError('Model binding unavailable or changed; explicit new setup required')
        if row['binding_sha256']!=digest([actor,project,str(row['model_id']),row['model_code'],row['provider_code'],
            str(row['credential_id']),row['credential_revision'],row['provider_revision'],row['max_output_tokens'],row['timeout_seconds']]):
            raise ValueError('Model binding identity changed')
        return row

    def disable(self,actor,project,binding_id):
        with self.database.transaction() as db:
            row=db.execute('''UPDATE skyra_code.coding_model_bindings SET is_enabled=false,disabled_at=COALESCE(disabled_at,now())
                WHERE owner_actor=%s AND project_id=%s AND binding_id=%s RETURNING binding_id''',(actor,project,binding_id)).fetchone()
            if not row:raise CatalogueConflict('Binding unavailable')
        return {'binding_id':str(row['binding_id']),'is_enabled':False}

    def verified_model_latencies(self, actor):
        with self.database.transaction() as db:
            rows = db.execute("""SELECT latest.model_id, latest.elapsed_client_ms FROM (
                SELECT DISTINCT ON (model_id) model_id, state, elapsed_client_ms
                FROM skyra_code.model_probe_observations WHERE owner_actor=%s
                AND provider_request_attempted
                ORDER BY model_id, observed_at DESC, observation_id DESC
            ) latest WHERE latest.state='valid_json_response'""", (actor,))
            return {str(row['model_id']): row['elapsed_client_ms'] for row in rows}


class BoundProvider:
    """Resolve a pinned protected key immediately before the one-attempt model call."""
    def __init__(self,store,vault,actor,project,binding_id,factory):
        self.store,self.vault,self.actor,self.project=store,vault,actor,project
        self.binding_id,self.factory=binding_id,factory
        row=store.checked(actor,project,binding_id)
        self.provider,self.model=row['provider_code'],row['model_code']
        self.timeout,self.max_output_tokens=row['timeout_seconds'],row['max_output_tokens']
        self.binding_sha256=row['binding_sha256'];self.thinking_level=None

    def check_scope(self,actor,project):
        if (actor,project)!=(self.actor,self.project):raise ValueError('Model binding outside owner/project scope')
        row=self.store.checked(actor,project,self.binding_id)
        if (row['binding_sha256']!=self.binding_sha256 or
            (self.provider,self.model,self.timeout,self.max_output_tokens)!=(row['provider_code'],row['model_code'],row['timeout_seconds'],row['max_output_tokens'])):
            raise ValueError('Model binding configuration changed')
        return row

    def review_settings(self):
        row=self.check_scope(self.actor,self.project)
        return {'binding_id':self.binding_id,'key_slot':row['key_slot'],'credential_revision':row['credential_revision'],'max_context_bytes':24000}

    def complete(self,system,context,schema):
        row=self.check_scope(self.actor,self.project)
        # Bounded disclosure is validated before the key is decrypted or a provider is constructed.
        if not isinstance(context,str) or len(context.encode('utf-8'))>24000:raise ValueError('Model context exceeds reviewed 24 KB limit')
        secret=self.vault.read(self.actor,str(row['provider_id']),
                              row['key_slot'],expected_revision=row['credential_revision'])
        provider=self.factory(self.provider,self.model,secret,timeout=self.timeout,max_output_tokens=self.max_output_tokens,
                              force_official_endpoint=True)
        return provider.complete(system,context,schema)

def register_bindings(runtime,store,vault,actor,factory):
    for row in store.list(actor):
        if not row['is_enabled']:continue
        try:
            provider=BoundProvider(store,vault,actor,row['project_id'],row['binding_id'],factory)
        except ValueError:continue
        alias=row['runtime_provider'];prior=runtime.providers.get(alias)
        if prior is not None and getattr(prior,'binding_sha256',None)!=provider.binding_sha256:
            raise CatalogueConflict('Runtime binding identity collision')
        runtime.providers.setdefault(alias,provider)


def register_approved_auto_route(runtime, store, vault, actor, project, binding_ids, factory):
    """Register the ordered binding IDs from an approved project policy."""
    from .provider_routing import ProjectAutoProvider, ProviderCandidate, select_verified_candidates

    candidates = []
    latencies = store.verified_model_latencies(actor)
    for binding_id in dict.fromkeys(binding_ids):
        binding = BoundProvider(store, vault, actor, project, binding_id, factory)
        row = binding.check_scope(actor, project)
        candidates.append((ProviderCandidate(binding, str(row['credential_id'])), latencies.get(str(row['model_id']))))
    selected = select_verified_candidates(candidates)
    if not selected:
        return None
    route = ProjectAutoProvider(actor, project, selected)
    alias = 'catalogue_auto_' + route.binding_sha256
    runtime.providers.setdefault(alias, route)
    return alias


def restore_auto_routes(path, runtime, store, vault, actor, factory):
    """Load standing project approvals from the host's private workbench state."""
    if not path.exists():
        return {}
    with path.open(encoding='utf-8') as config:
        raw = config.read(65537)
    if len(raw) > 65536:
        raise ValueError('Auto route configuration is too large')
    routes = json.loads(raw)
    if not isinstance(routes, dict) or len(routes) > 64:
        raise ValueError('Auto routes must be keyed by project')
    for project, binding_ids in routes.items():
        if (not project or not isinstance(binding_ids, list) or not 1 <= len(binding_ids) <= 64
                or any(not isinstance(value, str) or str(UUID(value)) != value for value in binding_ids)):
            raise ValueError('Auto routes require ordered canonical binding IDs')
    restored = {}
    for project, binding_ids in routes.items():
        alias = register_approved_auto_route(runtime, store, vault, actor, project, binding_ids, factory)
        if alias is not None:
            restored[project] = alias
    return restored
