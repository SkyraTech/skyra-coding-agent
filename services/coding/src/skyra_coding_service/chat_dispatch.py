"""Bounded host-owned chat dispatch. Browser lifetime does not own execution."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,asynccontextmanager,nullcontext
import sqlite3
import threading
import json
import logging

try:
    from jarvis_core import Core, Conflict as JarvisConflict, Denied as JarvisDenied
except ImportError:
    Core = None
    JarvisConflict = None
    JarvisDenied = None

from .errors import Conflict as LocalConflict, Denied as LocalDenied
from .store.coding_store import CodingStore

CONFLICT_ERRORS = tuple(e for e in (LocalConflict, JarvisConflict) if e is not None)
DENIED_ERRORS = tuple(e for e in (LocalDenied, JarvisDenied) if e is not None)
Conflict = JarvisConflict or LocalConflict
Denied = JarvisDenied or LocalDenied


class ChatCapacityError(ValueError):pass

SAFE_FAILURES=frozenset({'dispatch_failed','generation_failed','invalid_model_response','context_budget_exceeded','provider_timeout','provider_connection_failed','provider_output_limit','provider_incomplete_response'}|{'provider_http_'+str(code) for code in (400,401,403,404,408,413,429,500,502,503,504)})


class ChatDispatcher:
    def __init__(self,database,runtime,*,workers=2,capacity=8,per_actor=4,store_factory=None):
        if any(type(value) is not int for value in (workers,capacity,per_actor)) or not 1<=workers<=capacity<=32 or not 1<=per_actor<=capacity:raise ValueError('Invalid chat capacity')
        self.database=database;self.runtime=runtime;self.capacity=capacity;self.per_actor=per_actor
        self.store_factory=store_factory
        self.lock=threading.RLock();self.jobs={};self.closed=False
        self.on_terminal=None
        self.executor=ThreadPoolExecutor(max_workers=workers,thread_name_prefix='skyra-chat')

    def _store(self):
        if self.store_factory is not None:
            return self.store_factory()
        if Core is None:
            raise RuntimeError('Core store is unavailable and no store_factory was provided')
        return Core(self.database)

    def _view(self,actor,turn):
        with closing(self._store()) as core:data=core.model_turn(actor,turn)
        result={'turn_id':data['id'],'project':data['project'],'conversation':data['conversation'],'state':data['state']}
        if data['state']=='failed':result['failure']=data['error'] if data.get('error') in SAFE_FAILURES else 'generation_failed'
        return result

    def status(self,actor,turn):
        result=self._view(actor,turn)
        result['scheduling']=self._scheduling(turn,result['state'])
        return result

    def _scheduling(self,turn,state):
        # Internal observation only: callers must already have checked canonical ownership.
        # No new Core connection while a caller holds SQLite's write transaction.
        with self.lock:job=self.jobs.get(turn)
        return 'terminal' if state in {'completed','failed','interrupted'} else 'running' if job and job[1].running() else 'queued' if job else 'unobserved' if state=='generating' else 'not_started'

    def responses(self,actor,chat,message_ids):
        if not isinstance(message_ids,list) or not 1<=len(message_ids)<=60 or any(type(value) is not int or not 1<=value<=9007199254740991 for value in message_ids) or len(set(message_ids))!=len(message_ids):raise ValueError('Invalid response history selection')
        with closing(self._store()) as core:
            project=core.conversation_project(actor,chat)
            selected=json.dumps(message_ids)
            owned=core.db.execute("SELECT count(*) FROM messages WHERE conversation=? AND role='user' AND id IN (SELECT value FROM json_each(?))",(chat,selected)).fetchone()[0]
            if owned!=len(message_ids):
                raise (LocalDenied if isinstance(core, CodingStore) else Denied)('Response history outside chat')
            rows=core.db.execute('SELECT id,user_message,state,error FROM model_turns WHERE conversation=? AND user_message IN (SELECT value FROM json_each(?)) ORDER BY user_message LIMIT 61',(chat,selected)).fetchall()
            if len(rows)>len(message_ids) or len({row['user_message'] for row in rows})!=len(rows):
                raise (LocalConflict if isinstance(core, CodingStore) else Conflict)('Response history identity changed')
        items=[]
        with self.lock:jobs={turn:future.running() for turn,(_,future) in self.jobs.items()}
        for row in rows:
            item={'turn_id':row['id'],'message_id':row['user_message'],'state':row['state']}
            if row['state']=='failed':item['failure']=row['error'] if row['error'] in SAFE_FAILURES else 'generation_failed'
            if row['state'] in {'planned','generating'}:item['scheduling']='running' if jobs.get(row['id']) else 'queued' if row['id'] in jobs else 'unobserved' if row['state']=='generating' else 'not_started'
            items.append(item)
        return {'project':project,'conversation':chat,'items':items}

    def start(self,actor,turn):
        result=self._view(actor,turn)  # Ownership must precede any scheduler disclosure.
        with self.lock:
            if self.closed:raise ChatCapacityError('Chat execution is shutting down')
            if turn not in self.jobs and result['state']=='planned':
                if len(self.jobs)>=self.capacity or sum(owner==actor for owner,_ in self.jobs.values())>=self.per_actor:raise ChatCapacityError('Chat capacity reached; saved message remains planned')
                future=self.executor.submit(self._run,actor,turn)
                self.jobs[turn]=(actor,future)
        return self.status(actor,turn)

    def _run(self,actor,turn):
        try:
            with closing(self._store()) as core:
                # A queued Stop or an earlier completion cannot dispatch another call.
                if core.model_turn(actor,turn)['state']=='planned':self.runtime.generate(core,actor,turn)
        except Exception:
            # Do not leak provider/source details. Never replay uncertain dispatch.
            with closing(self._store()) as core:
                data=core.model_turn(actor,turn)
                with core.transaction():
                    if core.db.execute("UPDATE model_turns SET state='failed',error='dispatch_failed' WHERE id=? AND state IN ('planned','generating')",(turn,)).rowcount:
                        core._event(data['project'],'model_turn.dispatch_failed',turn)
        finally:
            with self.lock:self.jobs.pop(turn,None)
            if self.on_terminal is not None and not self.closed:
                try:self.on_terminal(actor,turn)
                except Exception:
                    logging.getLogger(__name__).warning('Background continuation unavailable; inspect saved goal status')

    def stop(self,actor,turn):
        host=getattr(self.runtime,'document_host',None)
        with host.turn_lock if host is not None else nullcontext():
            result=self._view(actor,turn)
            if result['state'] in {'planned','generating'}:
                with closing(self._store()) as core:
                    try:core.interrupt_model_turn(actor,turn)
                    except CONFLICT_ERRORS:pass  # A completion winning the race remains completed.
            result=self.status(actor,turn)
            if host is not None and result['state']=='interrupted':
                try:result['document_cancellation']=host.cancel_turn(actor,turn)
                except (OSError,sqlite3.Error,ValueError):
                    result['document_cancellation']={'cancelled':0,'unavailable':1}
        # Keep the slot until the executor actually drains this work item. Cancelling
        # a Future and freeing its slot early would leave cancelled items in the
        # executor's internal queue, allowing repeated Start/Stop to grow it unbounded.
        # _run observes the interrupted state and skips provider dispatch.
        return result

    def close(self):
        with self.lock:
            if self.closed:return
            self.closed=True
            queued=[(owner,turn) for turn,(owner,future) in self.jobs.items() if future.cancel()]
            for _,turn in queued:self.jobs.pop(turn,None)
        for actor,turn in queued:
            with closing(self._store()) as core:
                if core.model_turn(actor,turn)['state']=='planned':
                    try:core.interrupt_model_turn(actor,turn)
                    except CONFLICT_ERRORS:pass
        # Running provider calls are not falsely claimed to be remotely cancelled.
        self.executor.shutdown(wait=False,cancel_futures=True)


def install_chat_dispatch(app,database,runtime,*,store_factory=None):
    from fastapi import HTTPException,Request
    from pydantic import BaseModel,ConfigDict,Field
    dispatcher=ChatDispatcher(database,runtime,store_factory=store_factory)
    def invoke(request,turn,operation):
        caller=getattr(request.state,'principal',None)
        if caller is None or caller.role!='controller':raise HTTPException(403,'Controller required')
        try:return operation(caller.actor,turn)
        except DENIED_ERRORS:raise HTTPException(403,'Chat unavailable') from None
        except ChatCapacityError:raise HTTPException(429,'Chat capacity reached; saved request is preserved') from None
    @app.post('/v1/model-turns/{turn}/start')
    def start(turn:str,request:Request):return invoke(request,turn,dispatcher.start)
    @app.get('/v1/model-turns/{turn}/dispatch')
    def status(turn:str,request:Request):return invoke(request,turn,dispatcher.status)
    @app.post('/v1/model-turns/{turn}/stop')
    def stop(turn:str,request:Request):return invoke(request,turn,dispatcher.stop)
    class ResponseHistory(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        message_ids:list[int]=Field(min_length=1,max_length=60)
    @app.post('/v1/conversations/{chat}/response-status')
    def responses(chat:str,body:ResponseHistory,request:Request):
        caller=getattr(request.state,'principal',None)
        if caller is None or caller.role!='controller':raise HTTPException(403,'Controller required')
        try:return dispatcher.responses(caller.actor,chat,body.message_ids)
        except DENIED_ERRORS:raise HTTPException(403,'Response history unavailable') from None
        except CONFLICT_ERRORS:raise HTTPException(409,'Response history identity changed') from None
        except ValueError:raise HTTPException(400,'Invalid response history selection') from None
    previous_lifespan=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(application):
        try:
            async with previous_lifespan(application) as state:yield state
        finally:dispatcher.close()
    app.router.lifespan_context=lifespan
    return dispatcher
