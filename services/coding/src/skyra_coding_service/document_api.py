"""Authenticated conversation document output routes; service is host-injected.

Submission stays with the trusted tool dispatcher. These routes accept no actor,
principal, filesystem root, artifact handle or operation permission from clients.
"""
from contextlib import closing
import sqlite3

from fastapi import HTTPException, Query, Request
from jarvis_core import Core, Conflict, Denied
from .errors import Denied as CodingDenied, Conflict as CodingConflict
from skyra_file_skills.document_agent import DocumentAgentError
from .attachments import ID
from .document_chats import ConversationDocuments


def install_document_routes(app, database, documents):
    if not isinstance(documents, ConversationDocuments):
        raise ValueError('Trusted document service required')

    def run(request, conversation, job, operation):
        caller = getattr(request.state, 'principal', None)
        if caller is None or caller.role != 'controller':
            raise HTTPException(403, 'Controller required')
        if any(not isinstance(value, str) or not ID.fullmatch(value) for value in (conversation, job)):
            raise HTTPException(400, 'Invalid document reference')
        try:
            with closing(Core(database)) as core:
                return operation(core, caller.actor)
        except (CodingDenied, Denied):
            raise HTTPException(403, 'Conversation document unavailable') from None
        except (CodingConflict, Conflict):
            raise HTTPException(409, 'Document identity changed') from None
        except ValueError:
            raise HTTPException(400, 'Invalid document request') from None
        except (DocumentAgentError, OSError, sqlite3.Error):
            raise HTTPException(503, 'Local document storage unavailable') from None

    @app.get('/v1/conversations/{conversation}/documents/{job}')
    def status(conversation: str, job: str, request: Request):
        return run(request, conversation, job, lambda core, actor: documents.status(core, actor, conversation, job))

    @app.post('/v1/conversations/{conversation}/documents/{job}/stop')
    def stop(conversation: str, job: str, request: Request):
        return run(request, conversation, job, lambda core, actor: documents.stop(core, actor, conversation, job))

    @app.get('/v1/conversations/{conversation}/documents/{job}/artifacts')
    def artifacts(conversation: str, job: str, request: Request):
        return run(request, conversation, job, lambda core, actor: documents.artifacts(core, actor, conversation, job))

    @app.get('/v1/conversations/{conversation}/documents/{job}/content')
    def content(conversation: str, job: str, request: Request,
                name: str = Query(..., min_length=1, max_length=32, pattern=r'^[a-z0-9][a-z0-9.-]*$'),
                offset: int = Query(0, ge=0, le=24_000_000), limit: int = Query(32768, ge=1, le=32768)):
        return run(request, conversation, job, lambda core, actor: documents.content_chunk(core, actor, conversation, job, name, offset, limit))
