"""Owner-scoped metadata repository; catalogue entries grant no execution rights."""
import hashlib
import json
import re
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .postgres import CatalogueConflict

ADAPTERS = (
    {'key': 'gemini_generate_content', 'label': 'Gemini GenerateContent'},
    {'key': 'openai_chat_completions', 'label': 'OpenAI-compatible Chat Completions'},
)


class ProviderInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    provider_code: str = Field(min_length=1, max_length=64, pattern=r'^[a-z][a-z0-9_]*$')
    display_name: str = Field(min_length=1, max_length=120)
    adapter_key: str = Field(max_length=48)
    base_url: str = Field(min_length=1, max_length=2048)
    is_enabled: bool = False

    @field_validator('display_name')
    @classmethod
    def name(cls, value):
        if value != value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError('Use a trimmed display name without control characters')
        return value

    @field_validator('adapter_key')
    @classmethod
    def adapter(cls, value):
        if value not in {item['key'] for item in ADAPTERS}:
            raise ValueError('Unsupported protocol adapter')
        return value

    @field_validator('base_url')
    @classmethod
    def url(cls, value):
        if re.search(r'[\s\\]', value) or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid endpoint')
        try:
            url = urlsplit(value)
            port = url.port
        except ValueError:
            raise ValueError('Invalid endpoint') from None
        if (not url.hostname or url.username is not None or url.password is not None
                or '?' in value or '#' in value or '%' in url.netloc
                or url.scheme not in {'https', 'http'}
                or (url.scheme == 'http' and url.hostname not in {'localhost', '127.0.0.1', '::1'})
                or (port is not None and port == 0)):
            raise ValueError('Use HTTPS or loopback HTTP without credentials, query or fragment')
        return value.rstrip('/')


class CreateProvider(ProviderInput):
    request_id: str

    @field_validator('request_id')
    @classmethod
    def request(cls, value):
        if str(UUID(value)) != value:
            raise ValueError('Canonical UUID required')
        return value


class UpdateProvider(CreateProvider):
    expected_revision: int = Field(ge=0, le=9007199254740991)


FIELDS = ('provider_id', 'provider_code', 'display_name', 'adapter_key', 'base_url',
          'is_enabled', 'revision', 'created_at', 'updated_at')


def public(row):
    return {key: (str(row[key]) if key == 'provider_id' else
                 row[key].isoformat() if key.endswith('_at') else row[key]) for key in FIELDS}


class ProviderCatalogue:
    def __init__(self, database):
        self.database = database

    def list(self, actor):
        with self.database.transaction() as db:
            return [public(row) for row in db.execute(
                'SELECT * FROM skyra_code.model_providers WHERE owner_actor=%s ORDER BY display_name,provider_id LIMIT 100', (actor,))]

    def mutate(self, actor, data, provider_id=None):
        body = data.model_dump()
        request = body.pop('request_id')
        revision = body.pop('expected_revision', None)
        digest = hashlib.sha256(json.dumps([provider_id, revision, body], sort_keys=True,
            separators=(',', ':'), ensure_ascii=False).encode('utf-8')).hexdigest()
        # Serialize one owner's catalogue writes, including the catalogue size bound.
        lock = int.from_bytes(hashlib.sha256(('provider-catalogue:' + actor).encode()).digest()[:8], 'big', signed=True)
        with self.database.transaction() as db:
            db.execute('SELECT pg_advisory_xact_lock(%s)', (lock,))
            receipt = db.execute('''SELECT * FROM skyra_code.model_providers WHERE owner_actor=%s
                AND (created_request_id=%s OR last_request_id=%s) FOR UPDATE''', (actor, request, request)).fetchone()
            if receipt:
                key = 'created_request_sha256' if str(receipt['created_request_id']) == request else 'last_request_sha256'
                if receipt[key] != digest:
                    raise CatalogueConflict('Request identity has different content')
                return {'provider': public(receipt), 'replayed': True, 'request_id': request}
            if provider_id is None:
                if db.execute('SELECT count(*) AS n FROM skyra_code.model_providers WHERE owner_actor=%s', (actor,)).fetchone()['n'] >= 100:
                    raise CatalogueConflict('Provider catalogue limit reached')
                row = db.execute('''INSERT INTO skyra_code.model_providers
                    (owner_actor,provider_code,display_name,adapter_key,base_url,is_enabled,
                    created_request_id,created_request_sha256,last_request_id,last_request_sha256)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
                    (actor, *(body[key] for key in ('provider_code','display_name','adapter_key','base_url','is_enabled')),
                     request,digest,request,digest)).fetchone()
            else:
                row = db.execute('''UPDATE skyra_code.model_providers SET
                    provider_code=%s,display_name=%s,adapter_key=%s,base_url=%s,is_enabled=%s,
                    revision=revision+1,updated_at=GREATEST(clock_timestamp(),updated_at),
                    last_request_id=%s,last_request_sha256=%s
                    WHERE owner_actor=%s AND provider_id=%s AND revision=%s RETURNING *''',
                    (*(body[key] for key in ('provider_code','display_name','adapter_key','base_url','is_enabled')),
                     request,digest,actor,provider_id,revision)).fetchone()
                if row is None:
                    raise CatalogueConflict('Provider missing or changed; reload catalogue')
            return {'provider': public(row), 'replayed': False, 'request_id': request}
