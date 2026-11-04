"""Private host-only key storage. No renderer key upload or plaintext read route."""
import hashlib
import json
import re


class CredentialVault:
    def __init__(self, database, protect):
        self.database, self.protect = database, protect

    def store(self, actor, provider_id, slot, secret):
        if not re.fullmatch(r'(GEMINI|GROQ|NVIDIA)_API_KEY(?:_[0-9]+)?',slot) or not isinstance(secret,str) or not 20<=len(secret)<=1024 or any(c.isspace() for c in secret):
            raise ValueError('Invalid provider credential')
        digest=hashlib.sha256(secret.encode()).hexdigest()
        envelope=json.dumps(dict(owner=actor,provider_id=provider_id,key_slot=slot,key=secret),separators=(',',':'))
        ciphertext=self.protect(envelope)
        with self.database.transaction() as db:
            owner=db.execute('SELECT owner_actor FROM skyra_code.model_providers WHERE provider_id=%s FOR UPDATE',(provider_id,)).fetchone()
            if not owner or owner['owner_actor']!=actor:raise ValueError('Provider unavailable')
            db.execute('''INSERT INTO skyra_code.provider_credentials(provider_id,key_slot,key_ciphertext,key_sha256)
                VALUES (%s,%s,%s,%s) ON CONFLICT(provider_id,key_slot) DO UPDATE SET
                key_ciphertext=EXCLUDED.key_ciphertext,key_sha256=EXCLUDED.key_sha256,
                revision=provider_credentials.revision+1,updated_at=clock_timestamp()
                WHERE provider_credentials.key_sha256<>EXCLUDED.key_sha256''',(provider_id,slot,ciphertext,digest))

    def statuses(self, actor):
        with self.database.transaction() as db:
            return [dict(provider_id=str(row['provider_id']),provider_code=row['provider_code'],key_slot=row['key_slot'],
                         is_enabled=row['is_enabled'],protection_scheme=row['protection_scheme']) for row in db.execute('''
                SELECT p.provider_id,p.provider_code,c.key_slot,c.is_enabled,c.protection_scheme
                FROM skyra_code.provider_credentials c JOIN skyra_code.model_providers p USING(provider_id)
                WHERE p.owner_actor=%s ORDER BY p.provider_code,c.key_slot''',(actor,))]

    def read(self, actor, provider_id, slot, *, expected_revision=None):
        with self.database.transaction() as db:
            row=db.execute('''SELECT c.key_ciphertext,c.key_sha256 FROM skyra_code.provider_credentials c
                JOIN skyra_code.model_providers p USING(provider_id)
                WHERE p.owner_actor=%s AND p.provider_id=%s AND c.key_slot=%s AND c.is_enabled
                AND (%s::bigint IS NULL OR c.revision=%s)''',
                (actor,provider_id,slot,expected_revision,expected_revision)).fetchone()
        if row is None:raise ValueError('Credential unavailable')
        try:
            data=json.loads(self.protect(row['key_ciphertext'],decrypt=True))
            if (data['owner'],data['provider_id'],data['key_slot'])!=(actor,provider_id,slot):raise ValueError()
            if hashlib.sha256(data['key'].encode()).hexdigest()!=row['key_sha256']:raise ValueError()
            return data['key']
        except Exception:
            raise ValueError('Protected credential could not be opened') from None
