"""Execution-time approval checks layered over the existing canonical file worker."""
from dataclasses import asdict
import hashlib
import re
from jarvis_core import Conflict
from .canonical import encode
from jarvis_runtime.responses import parse_object
from skyra_coding import FileWorker
from skyra_coding.workflow import CodingWorkflow
from skyra_coding.toolchains import executable_digest
from .workspaces import _directory


def digest(value):return hashlib.sha256(encode(value).encode()).hexdigest()


class ReviewedFileWorker(FileWorker):
    POLICY_PROTOCOL='goal-verification-v1'
    def _deliver_chat(self,core,actor,intent,token):
        if intent['action']!='write':return None
        import json
        payload=json.loads(intent['payload'])
        if payload.get('operation')!='deliver':return None
        payload=parse_object(intent['payload'],128000)
        run=CodingWorkflow(self).get(core,actor,payload['run'])
        request=run['request_id']
        if not isinstance(request,str) or not request.startswith('chat-change:'):return None
        proposal=request.removeprefix('chat-change:')
        if not re.fullmatch('[a-f0-9]{32}',proposal):raise Conflict('Invalid delivery run identity')
        rows=core.db.execute("""SELECT m.conversation,m.content FROM messages m JOIN conversations c ON c.id=m.conversation
            WHERE c.project=? AND m.role='tool' AND m.request_id=? LIMIT 2""",(intent['project'],'change-delivery:'+proposal)).fetchall()
        if len(rows)!=1:raise Conflict('No unique chat source-delivery approval')
        receipt=parse_object(rows[0]['content'],16000);chat=rows[0]['conversation']
        from .delivery_recovery import saved_recovery
        if saved_recovery(core,chat,proposal) is not None:raise Conflict('A recovered delivery must never replay')
        if receipt.get('kind')!='coding.source_delivery_approved' or receipt.get('task_id')!=intent['id'] or receipt.get('run_id')!=run['id']:raise Conflict('Source delivery approval changed')
        from .proposal_review import ProposalReview
        from .proposal_delivery import view_for,record
        review=ProposalReview(self)
        project,_,_,approval,view=view_for(review,core,actor,chat,proposal)
        status=review.observe(core,actor,chat,proposal)
        if project!=intent['project'] or not status['integrity_confirmed'] or status['state']!='completed' or record(review,core,actor,chat,proposal)['task_id']!=intent['id'] or not core.db.execute("SELECT 1 FROM events WHERE project=? AND subject=? AND kind=?",(project,intent['id'],'coding_delivery.reviewed:'+receipt['review_sha256'])).fetchone():raise Conflict('Verified source-delivery inputs changed')
        def operation(current):
            active=core.db.execute("SELECT 1 FROM coding_runs WHERE project=? AND resource=? AND state NOT IN ('failed','ready_for_review','cancelled')",(project,approval['plan']['resource'])).fetchone()
            result=({'passed':False,'state':'blocked_or_partial','written':[],'failure':{'type':'ActiveCodingRun'},'recovery_record':None}
                    if active else view.delivery.apply(core,actor,current))
            return view._report(intent['id'],'deliver',result)
        return core.perform_guarded(actor,intent['id'],token,operation)

    @classmethod
    def adapt(cls,worker):
        if isinstance(worker,cls):return worker
        targets=[{'project_id':project,'resource_id':target,'workspace_resource':binding[0],'directory':str(binding[1])}
                 for (project,target),binding in worker.delivery.targets.items()]
        result=cls(worker.workspaces,worker.evidence_root,worker.sandbox,targets)
        for name in ['profile_bindings','interpreter_bindings','toolchain_bindings']:
            getattr(result,name).update(getattr(worker,name))
        return result

    def perform(self,core,actor,task,token,supervise=None):
        intent=core._lease(actor,task,token)
        delivered=self._deliver_chat(core,actor,intent,token)
        if delivered is not None:return delivered
        linked=core.db.execute('SELECT id,request_id FROM coding_runs WHERE project=? AND task=?',(intent['project'],task)).fetchall()
        for link in linked:
            request=link['request_id']
            if not isinstance(request,str) or not request.startswith('chat-change:'):continue
            proposal=request.removeprefix('chat-change:')
            if not re.fullmatch('[a-f0-9]{32}',proposal):raise Conflict('Invalid reviewed run identity')
            rows=core.db.execute("""SELECT m.conversation,m.content FROM messages m JOIN conversations c ON c.id=m.conversation
                WHERE c.project=? AND m.role='tool' AND m.request_id=? LIMIT 2""",(intent['project'],'change-review:'+proposal)).fetchall()
            if len(rows)!=1:raise Conflict('Reviewed run has no unique durable approval')
            row=rows[0]
            try:
                approval=parse_object(row['content'],16000);plan=approval['plan'];chat=row['conversation']
                if 'authorization' in approval:
                    from .goal_verification_policy import validate as validate_policy
                    reference=approval['authorization']
                    validate_policy(self,core,actor,chat,proposal,reference)
                    prior_supervise=supervise
                    def policy_poll():
                        if prior_supervise:prior_supervise()
                        from jarvis_core.dispatch import DispatchStopped
                        try:validate_policy(self,core,actor,chat,proposal,reference)
                        except (Conflict,OSError,KeyError,TypeError):raise DispatchStopped('verification_policy_inactive') from None
                    supervise=policy_poll
                if approval['kind']!='coding.change_approved' or approval['proposal_id']!=proposal or approval['run_id']!=link['id'] or plan['chat']!=chat or plan['project']!=intent['project'] or plan['proposal_id']!=proposal:raise ValueError('Approval identity changed')
                if core.conversation_project(actor,chat)!=intent['project']:raise ValueError('Approval outside project')
                source=core.db.execute("SELECT content FROM messages WHERE conversation=? AND id=? AND role='tool'",(chat,plan['proposal_message_id'])).fetchone()
                if source is None:raise ValueError('Proposal missing')
                record=parse_object(source['content'],16000);p=record['result']
                if record['kind']!='coding.investigation_result' or record['action']!='change' or digest(p)!=plan['proposal_sha256']:raise ValueError('Proposal changed')
                origin=core.model_turn(actor,p['turn_id'])
                binding=core.db.execute('SELECT directory,identity FROM coding_workspaces WHERE project=?',(intent['project'],)).fetchone()
                if origin['state']!='completed' or origin['conversation']!=chat or binding is None or binding['identity']!=origin['context']['workspace_identity']:raise ValueError('Original scope changed')
                _,identity=_directory(binding['directory'])
                if encode(identity)!=binding['identity']:raise ValueError('Original folder changed')
                run=CodingWorkflow(self).get(core,actor,link['id'])
                if run['resource']!=plan['resource'] or intent['resource']!=plan['resource']:raise ValueError('Run resource changed')
                from .revision_snapshot import resolve,scoped_worker
                workspace=resolve(self,intent['project'],proposal,plan)
                profile=self.profile(intent['project'],plan['resource'],plan['profile'])
                if digest(asdict(profile))!=plan['profile_sha256'] or executable_digest(profile.argv[0])!=plan['executable_sha256'] or digest(str(workspace.directory))!=plan['workspace_sha256'] or digest(workspace.original_hashes)!=plan['baseline_sha256']:raise ValueError('Approved runtime or snapshot changed')
                if p['path'] in profile.protected_paths:raise ValueError('Protected test mutation denied')
                if p['line_ending'] not in {'LF','CRLF'}:raise ValueError('Invalid line ending')
                newline='\r\n' if p['line_ending']=='CRLF' else '\n'
                steps=[{'action':'execute','payload':{'operation':'test','profile':profile.name},'expect':'complete'},
                       {'action':'write','payload':{'operation':'patch','path':p['path'],'expected_sha256':p['source_sha256'],'old':p['before'].replace('\n',newline),'new':p['after'].replace('\n',newline)},'expect':'success'},
                       {'action':'execute','payload':{'operation':'test','profile':profile.name},'expect':'success'},
                       {'action':'read','payload':{'operation':'diff'},'expect':'success'}]
                if 'authorization' in approval:
                    for expected_step in steps:expected_step['policy_guard']=self.POLICY_PROTOCOL
                if run['steps']!=steps or not 0<=run['position']<4:raise ValueError('Approved execution graph changed')
                step=steps[run['position']]
                if intent['action']!=step['action'] or parse_object(intent['payload'],16000)!=step['payload']:raise ValueError('Current action differs from approved graph')
                expected=dict(workspace.original_hashes)
                if run['position']>=2:expected[p['path']]=p['proposed_sha256']
                if any(workspace.read(path)['sha256']!=checksum for path,checksum in expected.items()):raise ValueError('Approved input hashes changed')
            except (ValueError,KeyError,TypeError,RecursionError,OSError):
                raise Conflict('Reviewed verification inputs require reconciliation') from None
            if 'snapshot_kind' in plan:
                view=scoped_worker(self,intent['project'],plan['resource'],workspace)
                return view.perform(core,actor,task,token,supervise=supervise)
        return super().perform(core,actor,task,token,supervise=supervise)
