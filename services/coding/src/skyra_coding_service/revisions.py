"""Exact-proposal feedback, within an existing task's reserved authority and budgets."""
import hashlib
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from .delegation import encoded


class RevisionInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    project_id: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=64)
    proposal_id: str = Field(min_length=1, max_length=64)
    context_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    response_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    feedback: str = Field(min_length=1, max_length=8000)
    allow_model_call: bool


class RevisionService:
    def __init__(self, coding, enabled=True):
        self.coding, self.builds = coding, coding.builds
        self.enabled = enabled is True

    def options(self, core, caller, identity):
        task = self.coding.task(core, caller, identity)
        job = self.builds.get(core, caller.actor, identity)
        cfg = job['config']
        calls, cycles = max(0, cfg['max_calls']-job['calls']), max(0, cfg['max_cycles']-job['cycle'])
        reason = ('service_disabled' if not self.enabled else
                  'not_reviewable' if task['state'] != 'waiting_review' or job['phase'] != 'review' or not job['proposal'] else
                  'control_pending' if job['control'] else
                  'deadline_expired' if core.clock() >= job['deadline'] else
                  'budget_exhausted' if not calls or not cycles or job['steps'] >= cfg['max_steps'] else
                  'connection_unavailable' if self.coding.connection(core, caller, task['connection_id'])['state'] != 'active' else None)
        return dict(schema_version=1, task_id=identity, project_id=task['project_id'], session_id=task['session_id'],
                    current_proposal_id=job['proposal'], eligible=reason is None, reason=reason,
                    remaining_calls=calls, remaining_cycles=cycles,
                    attempts=[dict(proposal_id=c['proposal'], cycle=c['cycle'], state=c['state'])
                              for c in job['cycles'] if c['proposal']])

    def request(self, core, caller, identity, body):
        with core.transaction():
            task = self.coding.task(core, caller, identity)
            if (body.project_id, body.session_id) != (task['project_id'], task['session_id']):
                raise self.coding.denied('Feedback outside task scope')
            job = self.builds.get(core, caller.actor, identity)
            prior = any((c['diagnostics'] or {}).get('proposal_review', {}).get('proposal') == body.proposal_id
                        for c in job['cycles'])
            if not prior and not self.options(core, caller, identity)['eligible']:
                raise self.coding.conflict('Correction is not available within this task approval')
            self.builds.request_revision(core, caller.actor, identity, body.proposal_id,
                body.context_sha256, body.response_sha256, body.feedback, body.allow_model_call)
            key = hashlib.sha256(encoded([identity, body.model_dump()]).encode()).hexdigest()
            core.append_message(caller.actor, task['session_id'], 'user', body.feedback, 'coding-review-feedback:' + key)
            core.append_message(caller.actor, task['session_id'], 'tool', encoded(dict(schema_version=1,
                kind='coding.revision_requested', task_id=identity, project_id=task['project_id'],
                session_id=task['session_id'], proposal_id=body.proposal_id,
                interpretation='Correction queued within the original reserved scope; not a tested or applied change.')),
                'coding-review-receipt:' + key)
            return self.coding.task(core, caller, identity)


def install_revision_api(app, coding, use, principal, enabled=True):
    service = RevisionService(coding, enabled)

    @app.get('/v1/coding-tasks/{identity}/revision')
    async def options(identity: str, request: Request):
        caller = principal(request, 'controller')
        return await use(lambda core: service.options(core, caller, identity))

    @app.post('/v1/coding-tasks/{identity}/revision')
    async def revision(identity: str, body: RevisionInput, request: Request):
        caller = principal(request, 'controller')
        return await use(lambda core: service.request(core, caller, identity, body))
