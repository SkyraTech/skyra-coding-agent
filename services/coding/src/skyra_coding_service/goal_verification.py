"""Read-only, bounded projection of existing proposal verification for a goal."""
import sqlite3
from jarvis_core import Conflict,Denied

STATES={'queued','running','waiting_approval','paused','completed','failed','cancelled','budget_limited','blocked','cancellation_requested'}
DELIVERY={'not_requested','pending','delivered','cancelled','reconciliation_required','not_applied'}


def observe(callback,core,actor,chat,proposal):
    unavailable={'proposal_id':proposal,'state':'unavailable','source_delivery':None,'source_current':None}
    if not callable(callback):return unavailable
    try:
        p=callback(core,actor,chat,proposal)
        if p is None:return {**unavailable,'state':'not_requested'}
        if not isinstance(p,dict) or p.get('chat')!=chat or p.get('proposal_id')!=proposal or p.get('scope')!='registered_snapshot' or p.get('state') not in STATES or p.get('source_delivery') not in DELIVERY or type(p.get('integrity_confirmed')) is not bool:raise ValueError('Verification scope changed')
        checks=p.get('checks')
        if not isinstance(checks,list) or len(checks)>2:raise ValueError('Verification checks changed')
        for index,c in enumerate(checks):
            if not isinstance(c,dict) or c.get('phase')!=('before' if index==0 else 'after') or type(c.get('passed')) is not bool or type(c.get('cleanup_confirmed')) is not bool or c.get('passed') and (type(c.get('exit_code')) is not int or c['exit_code']!=0 or not c['cleanup_confirmed']):raise ValueError('Verification proof changed')
        state='pending'
        if not p['integrity_confirmed']:state='unconfirmed'
        elif p['state']=='completed':
            state='passed' if p.get('run_state')=='ready_for_review' and p.get('position')==4 and p.get('maximum_steps')==4 and len(checks)==2 and all(c['cleanup_confirmed'] for c in checks) and checks[-1]['passed'] else 'unconfirmed'
        elif p['state'] in {'failed','cancelled','budget_limited','blocked'}:state='failed'
        delivery=p['source_delivery'];current=p.get('source_current')
        if delivery!='not_requested' and p['state']!='completed' or delivery=='delivered' and type(current) is not bool or delivery!='delivered' and current is not None:raise ValueError('Delivery proof changed')
        return {'proposal_id':proposal,'state':state,'source_delivery':delivery,'source_current':current}
    except (Conflict,Denied,ValueError,KeyError,TypeError,OSError,sqlite3.Error):return unavailable
