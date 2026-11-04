"""Explicitly budgeted NVIDIA acceptance against synthetic, isolated normal chats.

Never selects a real project or modifies the credential catalogue. Reservations
are durable before dispatch; re-running the same journal cannot reset the grant.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import zipfile
import xml.etree.ElementTree as ET

_grant_lease = None  # OS releases the exclusive byte lock even on abrupt exit.

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'services/coding/src'), str(ROOT / 'packages/file-skills/src'),
               str(ROOT.parent / 'skyra-jarvis/services/core/src'),
               str(ROOT.parent / 'skyra-jarvis/workers/coding/src'),
               str(ROOT.parent / 'skyra-jarvis/packages/agent-runtime/src'),
               str(ROOT.parent / 'skyra-jarvis/apps/desktop')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--journal', type=Path, required=True)
    parser.add_argument('--approved-calls', type=int, choices=[12], required=True)
    parser.add_argument('--document-only', action='store_true')
    args = parser.parse_args()
    journal = args.journal.resolve()
    if not journal.is_relative_to(ROOT / '.runtime'):
        raise ValueError('Private runtime journal required')
    journal.parent.mkdir(exist_ok=True)
    import msvcrt
    global _grant_lease
    _grant_lease = journal.with_suffix('.lock').open('a+b')
    _grant_lease.seek(0, os.SEEK_END)
    if not _grant_lease.tell():
        _grant_lease.write(b'0')
        _grant_lease.flush()
    _grant_lease.seek(0)
    msvcrt.locking(_grant_lease.fileno(), msvcrt.LK_NBLCK, 1)
    grant = {'grant': 'NVIDIA synthetic chat acceptance 2026-10-30', 'limit': args.approved_calls}
    if journal.exists():
        prior = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
        if not prior or prior[0] != grant:
            raise ValueError('Grant mismatch')
        reserved = [item['call'] for item in prior if item.get('event') == 'reserved']
        if reserved != list(range(1, len(reserved) + 1)):
            raise ValueError('Invalid reservation journal')
        spent = len(reserved)
    else:
        with journal.open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(grant) + '\n')
        spent = 0
    if spent >= args.approved_calls:
        print(json.dumps({'calls_used': spent, 'budget_exhausted': True, 'provider_calls': 0}))
        return
    from bootstrap import protect
    from jarvis_core import Core, Denied
    from skyra_coding_service.postgres import Database, private_dsn
    from skyra_coding_service.credentials import CredentialVault
    from skyra_coding_service.online_provider import NvidiaProvider
    from skyra_coding_service.project_chat import ProjectConversation
    from skyra_coding_service.document_host import DocumentHost
    from skyra_coding_service.workspaces import preview, register

    def record(value):
        with journal.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(value, allow_nan=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())

    state = Path(os.environ['LOCALAPPDATA']) / 'SkyraTech/CodingAgent/Workbench'
    actor = next(c['actor'] for c in json.loads((state / 'auth.json').read_text(encoding='utf-8'))
                 if c['role'] == 'controller')
    vault = CredentialVault(Database(private_dsn(state)), protect)
    slots = [s for s in vault.statuses(actor) if s['provider_code'] == 'nvidia' and s['is_enabled']]
    if len(slots) != 1:
        raise ValueError('Exactly one enabled NVIDIA credential required')
    slot = slots[0]
    provider = NvidiaProvider('nvidia', 'nvidia/nemotron-3-ultra-550b-a55b',
                              vault.read(actor, slot['provider_id'], slot['key_slot']),
                              timeout=120, max_output_tokens=4096, structured_output=True)
    with tempfile.TemporaryDirectory(prefix='skyra-synthetic-chat-') as temporary:
        root = Path(temporary)
        project = root / 'project'
        project.mkdir()
        (project / 'package.json').write_text(json.dumps({'name': 'synthetic-cafe', 'type': 'module',
            'devDependencies': {'typescript': '5.9.3', 'vite': '7.1.0'}}), encoding='utf-8')
        (project / 'README.md').write_text('Synthetic cafe project. Goal: accessible menu and table booking.\n', encoding='utf-8')
        core = Core(root / 'core.sqlite3')
        caller = SimpleNamespace(actor='owner', role='controller')
        review = preview(core, caller, str(project), 'Synthetic cafe')
        project_id = register(core, caller, str(project), 'Synthetic cafe', review['sha256'], 'open', True)['project_id']
        session = core.create_conversation('owner', project_id)
        core.set_policy('owner', project_id, 'full', [])
        host_root = root / 'host'
        host_root.mkdir()
        host = DocumentHost(root / 'core.sqlite3', host_root,
                            str(ROOT / '.runtime/document-reader-env/Scripts/python.exe'))

        class BoundProvider:
            model = provider.model
            calls = spent

            def check_scope(self, owner, scope):
                if (owner, scope) != ('owner', project_id):
                    raise Denied('Synthetic scope required')

            def complete(self, system, context, schema):
                raw = context.encode('utf-8')
                if len(raw) > 24000 or self.calls >= args.approved_calls:
                    raise ValueError('Acceptance grant exceeded')
                self.calls += 1
                record({'event': 'reserved', 'call': self.calls, 'context_bytes': len(raw),
                        'context_sha256': hashlib.sha256(raw).hexdigest(), 'transport_messages': 2,
                        'output_limit': 4096})
                start = time.monotonic()
                try:
                    content, usage = provider.complete(system, context, schema)
                    from skyra_coding_service.investigation import decision
                    try:
                        parsed = decision(content)
                        protocol = {'valid': True, 'action': parsed.get('action', 'answer')}
                    except (ValueError, TypeError, KeyError):
                        # Synthetic response only, retained privately for protocol diagnosis.
                        protocol = {'valid': False, 'synthetic_response': content}
                    record({'event': 'response', 'call': self.calls, 'seconds': round(time.monotonic()-start, 3),
                            'usage': usage, 'response_bytes': len(content.encode()), 'protocol': protocol})
                    return content, usage
                except Exception as error:
                    record({'event': 'provider_failure', 'call': self.calls,
                            'seconds': round(time.monotonic()-start, 3), 'kind': type(error).__name__,
                            'http_status': getattr(error, 'status_code', None)})
                    raise

        bound = BoundProvider()
        runtime = ProjectConversation({'catalogue_synthetic_nvidia': bound})
        runtime.document_host = host
        prompts = [
            'Inspect this synthetic project and explain its actual technology stack and stated goal. Cite the files you actually inspected. Do not invent implementation details.',
            'Create a short Word project brief for this synthetic cafe: accessible menu and table booking, with clear headings and a short delivery plan. Use document tools. Confirm artifacts before saying the document is ready.',
            'Convert the Word document you just created to Markdown using its owned job. Read a bounded reference to the generated Markdown and summarize the actual contents. Do not ask me to paste files.'
        ]
        if args.document_only:
            prompts = ['Create a short Word brief for this synthetic cafe (accessible menu and table booking), '
                       'then convert the created job to Markdown, read its content.md reference, and summarize it. '
                       'Use only three paragraph blocks with headings and text in the create_example format; '
                       'no tables. The title is added automatically, so do not repeat it as a block. '
                       'Use one create action, one convert action, one reference action, then answer. '
                       'Use exactly one JSON object per response and never repeat a JSON key.']
        try:
            for index, prompt in enumerate(prompts):
                if bound.calls >= args.approved_calls:
                    break
                turn = runtime.create(core, 'owner', session, provider='catalogue_synthetic_nvidia',
                                      mode='chat', content=prompt, request_id='acceptance-' + str(index))
                result = runtime.generate(core, 'owner', turn)
                record({'event': 'turn', 'index': index, 'state': result['state'], 'calls_used': bound.calls,
                        'error': result.get('error')})
                # Stop on provider failure, rather than spending the grant on retries.
                if result['state'] != 'completed':
                    break
            deadline = time.monotonic() + 60
            while host.jobs.diagnostics()['outstanding'] and time.monotonic() < deadline:
                time.sleep(.1)
            messages = core.messages('owner', session)
            artifacts = []
            for manifest_path in (host_root / 'document-artifacts').rglob('manifest.json'):
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
                for name, metadata in manifest['files'].items():
                    raw = (manifest_path.parent / name).read_bytes()
                    verified = len(raw) == metadata['size_bytes'] and hashlib.sha256(raw).hexdigest() == metadata['sha256']
                    evidence = {'name': name, 'size_bytes': len(raw), 'verified': verified}
                    if name.endswith('.docx'):
                        import io
                        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                            xml = ET.fromstring(archive.read('word/document.xml'))
                            ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
                            evidence['text'] = ' '.join(node.text or '' for node in xml.findall('.//w:t', ns))[:4000]
                            evidence['paragraph_styles'] = [node.attrib for node in xml.findall('.//w:pStyle', ns)][:20]
                    elif name == 'content.md':
                        evidence['text'] = raw.decode('utf-8')[:4000]
                    artifacts.append(evidence)
            record({'event': 'artifact_verification', 'files': artifacts})
            # Only synthetic history; retained privately for independent review.
            history = journal.with_suffix('.history-' + str(bound.calls) + '.json')
            history.write_text(json.dumps([dict(m) for m in messages], ensure_ascii=False), encoding='utf-8')
            record({'event': 'history', 'messages': len(messages), 'roles': [m['role'] for m in messages],
                    'calls_used': bound.calls, 'outstanding_jobs': host.jobs.diagnostics()['outstanding']})
            print(json.dumps({'calls_used': bound.calls, 'history_messages': len(messages), 'journal': str(journal)}))
        finally:
            host.jobs.close(wait=True)
            core.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'failed': type(error).__name__, 'private_diagnostics_withheld': True}))
        raise SystemExit(1) from None
