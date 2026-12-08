"""Bounded same-chat discovery and read-only observation of approved verification."""
import hashlib
from jarvis_core import Denied
from jarvis_runtime.responses import parse_object
from .proposal_review import ID


def catalogue(core,actor,chat):
    project=core.conversation_project(actor,chat);items=[]
    rows=core.db.execute("SELECT id,substr(content,1,16001) AS content FROM messages WHERE conversation=? AND role='tool' AND request_id LIKE 'change-review:%' ORDER BY id DESC LIMIT 4",(chat,)).fetchall()
    for row in rows[:3]:
        try:
            value=parse_object(row['content'],16000);plan=value['plan']
            if value.get('kind')!='coding.change_approved' or not isinstance(plan,dict) or plan.get('chat')!=chat or plan.get('project')!=project:continue
            proposal=value['proposal_id']
            if not isinstance(proposal,str) or not ID.fullmatch(proposal) or plan.get('proposal_id')!=proposal:continue
            items.append({'proposal_id':proposal,'message_id':row['id'],'sha256':hashlib.sha256(row['content'].encode()).hexdigest()})
        except (ValueError,KeyError,TypeError,RecursionError):continue
    return {'items':items,'maximum_items':3,'limited':len(rows)>3}


def observe(callback,core,actor,data,proposal):
    if not callable(callback) or not isinstance(proposal,str) or not ID.fullmatch(proposal):raise ValueError('Verification observation unavailable')
    chat=data['conversation'];core.conversation_project(actor,chat)
    selected=[row for row in data['context'].get('project_context',{}).get('snapshot_verifications',{}).get('items',[]) if row['proposal_id']==proposal]
    if len(selected)!=1:raise Denied('Verification outside captured chat scope')
    saved=selected[0]
    row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND id=? AND role='tool'",(chat,saved['message_id'])).fetchone()
    if row is None or hashlib.sha256(row['content'].encode()).hexdigest()!=saved['sha256']:raise ValueError('Approval evidence changed')
    result=callback(core,actor,chat,proposal)
    if result is None:raise ValueError('No accepted verification')
    return result
