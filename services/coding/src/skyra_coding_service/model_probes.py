"""Import completed bounded host diagnostics. No provider calls or secret access."""
from datetime import datetime
import hashlib
import json
import math
import re

from .postgres import CatalogueConflict

STATES={'valid_json_response','unexpected_response','request_failed','preflight_failed'}


def validate_report(plan_bytes,report):
    sha=hashlib.sha256(plan_bytes).hexdigest();plan=json.loads(plan_bytes)
    count=plan.get('maximum_calls')
    if (type(count) is not int or not 1<=count<=64 or plan.get('max_output_tokens')!=1024 or len(plan.get('models',[]))!=count
        or plan.get('context')!='Return the JSON object {"status":"ok"}.'
        or plan.get('system')!='Return only JSON matching the supplied schema. Do not add explanation or markdown.'
        or plan.get('schema')!={'type':'object','properties':{'status':{'type':'string','const':'ok'}},'required':['status'],'additionalProperties':False}
        or plan.get('automatic_retry') is not False or plan.get('automatic_key_rotation') is not False
        or plan.get('project_files_sent') is not False or plan.get('screenshots_sent') is not False
        or report.get('plan_sha256')!=sha):raise ValueError('Unsupported diagnostic plan')
    rows=report.get('observations')
    if not isinstance(rows,list) or len(rows)!=count or not all(isinstance(r,dict) for r in rows) or {r.get('index') for r in rows}!=set(range(count)):
        raise ValueError('Complete bounded probe journal required')
    validated=[]
    for row in rows:
        index=row['index']
        if type(index) is not int:raise ValueError('Integer probe index required')
        model=plan['models'][index]
        if (row.get('provider')!=model.get('provider') or row.get('model')!=model.get('model')
            or model.get('provider') not in {'gemini','groq','nvidia'} or row.get('state') not in STATES):raise ValueError('Probe identity mismatch')
        elapsed=row.get('elapsed_client_ms')
        if type(elapsed) not in {int,float} or not math.isfinite(elapsed) or not 0<=elapsed<3600000:raise ValueError('Invalid observed duration')
        if type(row.get('provider_request_attempted')) is not bool:raise ValueError('Missing attempt observation')
        if row['state']=='valid_json_response' and not row['provider_request_attempted']:raise ValueError('Successful probe requires a request attempt')
        start=datetime.fromisoformat(row['reserved_at']);finish=datetime.fromisoformat(row['finished_at'])
        if start.tzinfo is None or finish.tzinfo is None or finish<start:raise ValueError('Invalid observation times')
        usage=row.get('usage',{})
        if (not isinstance(usage,dict) or set(usage)-{'input_tokens','output_tokens','total_tokens','reasoning_tokens'}
            or any(type(v) is not int or not 0<=v<=1_000_000_000 for v in usage.values())):raise ValueError('Invalid usage projection')
        error=row.get('error_code')
        if error is not None and (not isinstance(error,str) or not re.fullmatch(
            r'(provider_http_[45][0-9]{2}|provider_timeout|provider_connection_failed|provider_output_limit|provider_incomplete_response|probe_failed)',error)):
            raise ValueError('Unsafe error projection')
        validated.append(dict(index=index,provider=model['provider'],model=model['model'],state=row['state'],
            elapsed=float(elapsed),attempted=row['provider_request_attempted'],error=error,usage=usage,start=start,finish=finish))
    return sha,validated


class ProbeStore:
    def __init__(self,database):self.database=database

    def import_report(self,actor,plan_bytes,report):
        sha,rows=validate_report(plan_bytes,report)
        with self.database.transaction() as db:
            for row in rows:
                model=db.execute('''SELECT m.model_id FROM skyra_code.provider_models m
                    JOIN skyra_code.model_providers p USING(provider_id) WHERE p.owner_actor=%s AND p.provider_code=%s AND m.model_code=%s''',
                    (actor,row['provider'],row['model'])).fetchone()
                if not model:raise CatalogueConflict('Diagnostic model is outside owner catalogue')
                prior=db.execute('''SELECT * FROM skyra_code.model_probe_observations
                    WHERE owner_actor=%s AND plan_sha256=%s AND probe_index=%s''',(actor,sha,row['index'])).fetchone()
                if prior:
                    expected=(str(model['model_id']),row['state'],row['elapsed'],row['attempted'],row['error'],row['usage'],row['start'],row['finish'])
                    actual=(str(prior['model_id']),prior['state'],prior['elapsed_client_ms'],prior['provider_request_attempted'],
                            prior['error_code'],prior['token_usage'],prior['started_at'],prior['observed_at'])
                    if expected!=actual:raise CatalogueConflict('Diagnostic receipt already recorded with different observations')
                    continue
                db.execute('''INSERT INTO skyra_code.model_probe_observations(owner_actor,model_id,plan_sha256,probe_index,state,
                    elapsed_client_ms,provider_request_attempted,error_code,token_usage,started_at,observed_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)''',
                    (actor,model['model_id'],sha,row['index'],row['state'],row['elapsed'],row['attempted'],row['error'],
                     json.dumps(row['usage'],allow_nan=False),row['start'],row['finish']))
        return len(rows)
