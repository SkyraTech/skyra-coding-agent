"""Final owned-job observations, never model-claimed completion or task inference."""
from jarvis_core import Denied
from skyra_file_skills.document_agent import DocumentAgentError


def incomplete_document_reply(host, core, actor, conversation, results):
    """Recheck submitted/referenced jobs after inference without dispatch or waiting.

    A successful job proves processing only. This guard cannot establish that a
    broader user goal, the document's facts or its visual styling are correct.
    """
    jobs=set();unconfirmed=False;last_error=False
    for entry in results:
        if entry.get('action')!='document':continue
        result=entry.get('result',{})
        for field in ('job_id','source_job_id'):
            value=result.get(field)
            if isinstance(value,str):jobs.add(value)
        unconfirmed|=result.get('error_code')=='document_admission_unconfirmed'
        last_error=bool(result.get('error'))
    if not jobs and not unconfirmed and not last_error:return None
    counts={'processing':0,'failed':0,'stopped':0,'unavailable':int(unconfirmed)}
    for job in sorted(jobs):
        try:
            if host is None:raise ValueError('Document host unavailable')
            status=host.documents.status(core,actor,conversation,job)
            state=status.get('state')
            if state in {'queued','running'}:counts['processing']+=1
            elif state=='failed':counts['failed']+=1
            elif state in {'cancelled','interrupted'}:counts['stopped']+=1
            elif state!='completed' or status.get('has_artifacts') is not True:counts['unavailable']+=1
        except (Denied,ValueError,DocumentAgentError):counts['unavailable']+=1
    if last_error and not any(counts.values()):counts['unavailable']=1
    if not any(counts.values()):return None
    labels={'processing':'still processing','failed':'failed','stopped':'stopped','unavailable':'unconfirmed or unavailable'}
    summary='; '.join(str(count)+' '+labels[key] for key,count in counts.items() if count)
    return ('Document work is not fully verified: '+summary+'. '
            'The requested document workflow is not confirmed complete. '
            'Existing outputs and recorded activity are retained; no replacement work was started. '
            'Check document status and outputs before continuing.')
