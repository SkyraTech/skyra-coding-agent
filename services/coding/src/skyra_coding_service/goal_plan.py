"""Bounded proposed plans; host identities and acceptance states are never model input."""
from .canonical import encode
try:
    from jarvis_core import Denied as JarvisDenied, Conflict as JarvisConflict
except ImportError:
    JarvisDenied = None
    JarvisConflict = None

from .errors import Denied as LocalDenied, Conflict as LocalConflict

DENIED_ERRORS = tuple(e for e in (JarvisDenied, LocalDenied) if e is not None)
CONFLICT_ERRORS = tuple(e for e in (JarvisConflict, LocalConflict) if e is not None)
PLAN_ERRORS = DENIED_ERRORS + CONFLICT_ERRORS + (ValueError, KeyError, TypeError)
Denied = JarvisDenied or LocalDenied
Conflict = JarvisConflict or LocalConflict

import hashlib
import re
from jarvis_runtime.responses import parse_object

ID=re.compile(r'^[a-f0-9]{32}$')

SCHEMA={'type':'object','additionalProperties':False,'properties':{
    'objective':{'type':'string','minLength':1,'maxLength':1000},
    **{name:{'type':'array','minItems':minimum,'maxItems':maximum,
        'items':{'type':'string','minLength':1,'maxLength':500},'uniqueItems':True}
       for name,minimum,maximum in [('steps',1,8),('acceptance',1,8),('assumptions',0,5),('questions',0,5)]}},
    'required':['objective','steps','acceptance','assumptions','questions']}


def validate(value):
    if not isinstance(value,dict) or set(value)!=set(SCHEMA['required']):raise ValueError('Invalid plan fields')
    if not isinstance(value['objective'],str) or not value['objective'].strip() or len(value['objective'])>1000:raise ValueError('Invalid plan objective')
    for name,minimum,maximum in [('steps',1,8),('acceptance',1,8),('assumptions',0,5),('questions',0,5)]:
        rows=value[name]
        if not isinstance(rows,list) or not minimum<=len(rows)<=maximum or any(not isinstance(row,str) or not row.strip() or len(row)>500 for row in rows):raise ValueError('Invalid plan entries')
        if len({row.strip().casefold() for row in rows})!=len(rows):raise ValueError('Duplicate plan entries')
    if len(encode(value).encode())>8000:raise ValueError('Plan exceeds budget')
    return value


def propose(data,index,value):
    value=validate(value)
    return {'goal_id':data['id'],'user_message_id':data['user_message'],'revision':index,
        'state':'proposed','acceptance_state':'unverified','starts_work':False,
        'objective':value['objective'],
        'steps':[{'id':str(n),'description':text,'state':'proposed'} for n,text in enumerate(value['steps'],1)],
        'acceptance':[{'id':str(n),'description':text,'state':'unverified'} for n,text in enumerate(value['acceptance'],1)],
        'assumptions':list(value['assumptions']),'questions':list(value['questions'])}


def proposed_reply(reply):
    notice='\n\nPlan status: proposed. Its acceptance criteria remain unverified; recording the plan did not authorize or execute implementation.'
    return reply[:16000-len(notice)]+notice


def _record(row):
    if not isinstance(row['content'],str) or len(row['content'])>16000:raise ValueError('Saved plan exceeds record limit')
    try:value=parse_object(row['content'],16000)
    except RecursionError:raise ValueError('Saved plan nesting exceeds limit') from None
    if not isinstance(value,dict) or not isinstance(value.get('result'),dict):raise ValueError('Invalid saved plan shape')
    plan=value['result']
    if value.get('kind')!='coding.investigation_result' or value.get('action')!='plan' or value.get('turn_id')!=plan.get('goal_id') or value.get('round')!=plan.get('revision'):raise ValueError('Invalid saved plan')
    if not isinstance(plan.get('goal_id'),str) or not ID.fullmatch(plan['goal_id']) or type(plan.get('revision')) is not int or not 1<=plan['revision']<=3 or type(plan.get('user_message_id')) is not int or plan['user_message_id']<1:raise ValueError('Invalid saved identity')
    if any(k not in plan for k in ['objective','assumptions','questions','steps','acceptance']):raise ValueError('Invalid saved plan fields')
    original={name:plan[name] for name in ['objective','assumptions','questions']}
    for name,state in [('steps','proposed'),('acceptance','unverified')]:
        if not isinstance(plan[name],list) or any(not isinstance(item,dict) or set(item)!={'id','description','state'} or item['id']!=str(n) or item['state']!=state for n,item in enumerate(plan[name],1)):raise ValueError('Invalid saved entries')
        original[name]=[item['description'] for item in plan[name]]
    expected=propose({'id':plan['goal_id'],'user_message':plan['user_message_id']},plan['revision'],original)
    if 'continued_from' in plan:
        link=plan['continued_from']
        if not isinstance(link,dict) or set(link)!={'goal_id','message_id','sha256'} or not isinstance(link['goal_id'],str) or not ID.fullmatch(link['goal_id']) or type(link['message_id']) is not int or not 0<link['message_id']<row['id'] or not isinstance(link['sha256'],str) or not re.fullmatch('[a-f0-9]{64}',link['sha256']):raise ValueError('Invalid continuation')
        expected['continued_from']=link
    if plan!=expected:raise ValueError('Saved plan is not a proposal')
    return plan


def catalogue(core,actor,conversation,*,store=None):
    """Bounded same-chat discovery only; no cross-project or authority inference."""
    target = store if store is not None else core
    if callable(target):
        target = target()
    target.conversation_project(actor,conversation);items=[]
    rows=target.db.execute("SELECT id,substr(content,1,16001) AS content FROM messages WHERE conversation=? AND role='tool' ORDER BY id DESC LIMIT 120",(conversation,)).fetchall()
    for row in rows:
        try:
            plan=_record(row);turn=target.model_turn(actor,plan['goal_id'])
            if turn['conversation']!=conversation or turn['state']!='completed' or turn['user_message']!=plan['user_message_id']:continue
            request=target.db.execute("SELECT content FROM messages WHERE id=? AND conversation=? AND role='user'",(plan['user_message_id'],conversation)).fetchone()
            if request is None:continue
        except PLAN_ERRORS:continue
        items.append({'goal_id':plan['goal_id'],'message_id':row['id'],'sha256':hashlib.sha256(row['content'].encode()).hexdigest(),
                      'request_sha256':hashlib.sha256(request['content'].encode()).hexdigest(),
                      'objective':plan['objective'][:300],'revision':plan['revision']})
        if len(items)==3:break
    return {'plans':items,'tool_records_examined':len(rows),'discovery_limit':120,'discovery_limited':len(rows)==120,'maximum_plans':3,'plan_limit_reached':len(items)==3}


def recall(core,actor,data,goal,*,store=None):
    if not isinstance(goal,str) or not ID.fullmatch(goal):raise ValueError('Invalid goal reference')
    target = store if store is not None else core
    if callable(target):
        target = target()
    conversation=data['conversation'];target.conversation_project(actor,conversation)
    matches=[row for row in data['context'].get('project_context',{}).get('goal_plans',{}).get('plans',[]) if row['goal_id']==goal]
    if len(matches)!=1:raise ValueError('Goal outside captured scope')
    selected=matches[0]
    row=target.db.execute("SELECT id,substr(content,1,16001) AS content FROM messages WHERE conversation=? AND role='tool' AND id=?",(conversation,selected['message_id'])).fetchone()
    if row is None or hashlib.sha256(row['content'].encode()).hexdigest()!=selected['sha256']:raise ValueError('Saved plan changed')
    plan=_record(row);turn=target.model_turn(actor,goal)
    if plan['goal_id']!=goal or turn['conversation']!=conversation or turn['state']!='completed' or turn['user_message']!=plan['user_message_id']:raise ValueError('Goal provenance unavailable')
    request=target.db.execute("SELECT content FROM messages WHERE id=? AND conversation=? AND role='user'",(plan['user_message_id'],conversation)).fetchone()
    if request is None or hashlib.sha256(request['content'].encode()).hexdigest()!=selected['request_sha256']:raise ValueError('Original request unavailable or changed')
    result={**plan,'source_message_id':row['id'],'source_sha256':selected['sha256'],
            'original_request_excerpt':request['content'][:1000],'original_request_truncated':len(request['content'])>1000}
    while len(encode(result).encode())>9500 and result['original_request_excerpt']:
        result['original_request_excerpt']=result['original_request_excerpt'][:-100];result['original_request_truncated']=True
    if len(encode(result).encode())>9500:raise ValueError('Saved plan exceeds evidence budget')
    return result
