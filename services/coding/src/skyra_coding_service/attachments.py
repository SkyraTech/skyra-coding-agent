"""Conversation-owned local text uploads. Metadata is canonical; bytes are not prompts."""
import base64
import hashlib
import os
from pathlib import Path
import re
import stat
import uuid

try:
    from jarvis_core import Conflict as JarvisConflict, Denied as JarvisDenied
except ImportError:
    JarvisConflict = None
    JarvisDenied = None

from .errors import Conflict as LocalConflict, Denied as LocalDenied
from .store.coding_store import CodingStore


def _exceptions(core):
    if isinstance(core, CodingStore):
        return LocalConflict, LocalDenied
    return (JarvisConflict or LocalConflict), (JarvisDenied or LocalDenied)


from skyra_file_skills import LocalFiles, FileReadError
from skyra_file_skills.readers import safe_name, decode_text, linked
from skyra_file_skills.documents import EXTRACTABLE_EXTENSIONS, validate_document, DocumentReader

ID = re.compile(r'^[a-f0-9]{32}$')
HASH = re.compile(r'^[a-f0-9]{64}$')


class AttachmentStore:
    def __init__(self, core):
        self.core = core
        if isinstance(core, CodingStore):
            database = str(core.path.absolute())
        else:
            database = core.db.execute('PRAGMA database_list').fetchone()['file']
        if not database:
            raise ValueError('Persistent attachment storage required')
        self.root = Path(database).absolute().parent / 'attachments'

    def _folder(self, actor, conversation):
        Conflict, Denied = _exceptions(self.core)
        project = self.core.conversation_project(actor, conversation)
        if not ID.fullmatch(project) or not ID.fullmatch(conversation):
            raise Denied('Invalid attachment scope')
        target = self.root / project / conversation
        LocalFiles(self.root.parent)
        for parent in (self.root, self.root / project, target):
            parent.mkdir(mode=0o700, exist_ok=True)
            if linked(parent.lstat()) or not parent.is_dir():
                raise Denied('Attachment folder unavailable')
        LocalFiles(target)  # Also reject linked ancestors.
        return target

    def _row(self, actor, conversation, attachment):
        Conflict, Denied = _exceptions(self.core)
        self.core.conversation_project(actor, conversation)
        if not isinstance(attachment, str) or not ID.fullmatch(attachment):
            raise ValueError('Invalid attachment ID')
        row = self.core.db.execute('SELECT * FROM chat_attachments WHERE attachment_id=? AND conversation_id=?', (attachment, conversation)).fetchone()
        if row is None:
            raise Denied('Attachment unavailable')
        return row

    def get(self, actor, conversation, attachment):
        row = self._row(actor, conversation, attachment)
        return {key: row[key] for key in ('attachment_id', 'original_name', 'size_bytes', 'sha256', 'received_bytes', 'state')}

    def catalog(self, actor, conversation, before=0, limit=20):
        Conflict, Denied = _exceptions(self.core)
        if isinstance(self.core, CodingStore):
            try:
                return self.core.list_attachments(actor, conversation, before=before, limit=limit)
            except LocalDenied as e:
                raise Denied(str(e)) from None
        self.core.conversation_project(actor, conversation)
        if type(before) is not int or not 0 <= before <= 9007199254740991 or type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError('Invalid attachment page')
        rows = self.core.db.execute("SELECT rowid AS cursor,* FROM chat_attachments WHERE conversation_id=? AND state!='removed' AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT ?", (conversation, before, before, limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            item = self.get(actor, conversation, row['attachment_id'])
            item['referenced'] = self.core.db.execute("SELECT 1 FROM model_turns t,json_each(t.context,'$.project_context.attachments') a WHERE t.conversation=? AND json_extract(a.value,'$.id')=? LIMIT 1", (conversation, row['attachment_id'])).fetchone() is not None
            items.append(item)
        more = len(rows) > limit
        return {'items': items, 'has_more': more, 'next_before': rows[limit - 1]['cursor'] if more else 0}

    def content_chunk(self, actor, conversation, attachment, offset=0, limit=32768):
        if type(offset) is not int or not 0 <= offset <= 1048576 or type(limit) is not int or not 1 <= limit <= 32768:
            raise ValueError('Invalid download range')
        data = self.read_bytes(actor, conversation, attachment)
        if offset > len(data):
            raise ValueError('Download offset exceeds original bytes')
        chunk = data[offset:offset + limit]
        return {
            'attachment_id': attachment,
            'offset': offset,
            'next_offset': offset + len(chunk),
            'size_bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest(),
            'data': base64.b64encode(chunk).decode(),
            'complete': offset + len(chunk) == len(data),
        }

    def begin(self, actor, conversation, name, size, sha256, request_id):
        Conflict, Denied = _exceptions(self.core)
        if (not isinstance(name, str) or not 1 <= len(name) <= 160 or any(ord(c) < 32 or c in '\\/:<>"|?*' for c in name)
            or name.endswith((' ', '.')) or not safe_name(name, documents=True) or type(size) is not int or not 1 <= size <= 1048576
            or not isinstance(sha256, str) or not HASH.fullmatch(sha256) or not isinstance(request_id, str) or not ID.fullmatch(request_id)):
            raise ValueError('Invalid or unsupported attachment')
        with self.core.transaction():
            if isinstance(self.core, CodingStore):
                self._folder(actor, conversation)
                try:
                    return self.core.reserve_attachment(actor, conversation, name, size, sha256, request_id)
                except LocalConflict as e:
                    raise Conflict(str(e)) from None
                except LocalDenied as e:
                    raise Denied(str(e)) from None
            project = self.core.conversation_project(actor, conversation)
            old = self.core.db.execute('SELECT * FROM chat_attachments WHERE conversation_id=? AND request_id=?', (conversation, request_id)).fetchone()
            if old:
                if (old['original_name'], old['size_bytes'], old['sha256']) != (name, size, sha256):
                    raise Conflict('Attachment request changed')
                return self.get(actor, conversation, old['attachment_id'])
            used = self.core.db.execute("SELECT coalesce(sum(size_bytes),0) FROM chat_attachments WHERE conversation_id=? AND state!='removed'", (conversation,)).fetchone()[0]
            if used + size > 64 * 1048576:
                raise ValueError('Conversation attachment quota exceeded')
            attachment = uuid.uuid4().hex
            self._folder(actor, conversation)
            self.core.db.execute("INSERT INTO chat_attachments VALUES(?,?,?,?,?,0,'uploading',?,?)", (attachment, conversation, name, size, sha256, request_id, self.core.clock()))
            self.core._event(project, 'attachment.created', attachment)
            return self.get(actor, conversation, attachment)

    def chunk(self, actor, conversation, attachment, offset, encoded):
        Conflict, Denied = _exceptions(self.core)
        if type(offset) is not int or offset < 0 or not isinstance(encoded, str) or not 1 <= len(encoded) <= 43692:
            raise ValueError('Invalid attachment chunk')
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            raise ValueError('Invalid attachment encoding') from None
        if not 1 <= len(data) <= 32768:
            raise ValueError('Invalid attachment chunk size')
        with self.core.transaction():
            row = self._row(actor, conversation, attachment)
            if row['state'] not in {'uploading', 'ready'}:
                raise Conflict('Attachment cannot accept data')
            path = self._folder(actor, conversation) / (attachment + '.txt')
            if path.exists() or path.is_symlink():
                info = path.lstat()
                if linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise Denied('Attachment file unavailable')
            if offset + len(data) > row['size_bytes'] or offset > row['received_bytes']:
                raise Conflict('Attachment offset changed')
            if offset < row['received_bytes']:
                with path.open('rb') as stream:
                    stream.seek(offset)
                    previous = stream.read(len(data))
                if offset + len(data) > row['received_bytes'] or previous != data:
                    raise Conflict('Attachment chunk changed')
                return self.get(actor, conversation, attachment)
            if row['state'] == 'ready':
                raise Conflict('Attachment already complete')
            with path.open('r+b' if path.exists() else 'x+b') as stream:
                info = os.fstat(stream.fileno())
                if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
                    raise Denied('Attachment file unavailable')
                current = LocalFiles(path.parent)._path(path.name).stat()
                if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                    raise Denied('Attachment file changed')
                if info.st_size < offset:
                    raise Conflict('Attachment data missing')
                stream.truncate(offset)  # Repair only an uncommitted tail in this owned upload.
                stream.seek(offset)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            received = offset + len(data)
            state = 'uploading'
            if received == row['size_bytes']:
                raw = LocalFiles(path.parent).read_bytes(path.name)
                try:
                    if hashlib.sha256(raw).hexdigest() != row['sha256']:
                        raise ValueError('Attachment hash mismatch')
                    if Path(row['original_name']).suffix.lower() in EXTRACTABLE_EXTENSIONS:
                        validate_document(raw, row['original_name'])
                        state = 'ready'
                    elif raw.startswith((b'%PDF-', b'PK\x03\x04', b'\x89PNG', b'\xff\xd8\xff', b'GIF87a', b'GIF89a', b'{\\rtf')):
                        raise ValueError('Unsupported document or media content')
                    else:
                        decode_text(raw)
                        state = 'ready'
                except (ValueError, FileReadError):
                    state = 'failed'
            if isinstance(self.core, CodingStore):
                try:
                    return self.core.record_attachment_progress(
                        actor,
                        conversation,
                        attachment,
                        received_bytes=received,
                        state=state,
                        verified=(state == 'ready'),
                    )
                except LocalConflict as e:
                    raise Conflict(str(e)) from None
                except LocalDenied as e:
                    raise Denied(str(e)) from None
            else:
                self.core.db.execute('UPDATE chat_attachments SET received_bytes=?,state=? WHERE attachment_id=?', (received, state, attachment))
                if state != 'uploading':
                    self.core._event(self.core.conversation_project(actor, conversation), 'attachment.' + state, attachment)
                return self.get(actor, conversation, attachment)

    def read_bytes(self, actor, conversation, attachment):
        Conflict, Denied = _exceptions(self.core)
        row = self._row(actor, conversation, attachment)
        if row['state'] != 'ready':
            raise FileReadError('Attachment is not verified')
        folder = self._folder(actor, conversation)
        data = LocalFiles(folder).read_bytes(attachment + '.txt')
        if len(data) != row['size_bytes'] or hashlib.sha256(data).hexdigest() != row['sha256']:
            raise FileReadError('Attachment changed')
        return data

    def remove(self, actor, conversation, attachment):
        Conflict, Denied = _exceptions(self.core)
        if isinstance(self.core, CodingStore):
            try:
                result = self.core.mark_attachment_removed(actor, conversation, attachment)
            except LocalConflict as e:
                raise Conflict(str(e)) from None
            except LocalDenied as e:
                raise Denied(str(e)) from None
            folder = self._folder(actor, conversation)
            path = folder / (attachment + '.txt')
            if path.exists() or path.is_symlink():
                LocalFiles(folder)._path(path.name).unlink()
            return result
        else:
            with self.core.transaction():
                row = self._row(actor, conversation, attachment)
                referenced = self.core.db.execute(
                    "SELECT 1 FROM model_turns t,json_each(t.context,'$.project_context.attachments') a WHERE t.conversation=? AND json_extract(a.value,'$.id')=? LIMIT 1",
                    (conversation, attachment)
                ).fetchone()
                if referenced:
                    raise Conflict('Attachment belongs to saved chat history')
                self.core.db.execute("UPDATE chat_attachments SET state='removed' WHERE attachment_id=?", (attachment,))
                if row['state'] != 'removed':
                    self.core._event(self.core.conversation_project(actor, conversation), 'attachment.removed', attachment)
            folder = self._folder(actor, conversation)
            path = folder / (attachment + '.txt')
            if path.exists() or path.is_symlink():
                LocalFiles(folder)._path(path.name).unlink()
            return self.get(actor, conversation, attachment)

    def read_text(self,actor,conversation,attachment,start_line=1,max_lines=16,*,start_page=None,max_pages=None,sheet_name=None,cell_range=None,json_pointer=None,csv_selection=None,xml_path=None,yaml_selection=None):
        raw=self.read_bytes(actor,conversation,attachment)
        name=self._row(actor,conversation,attachment)['original_name']
        from skyra_file_skills.selection_tools import extract
        selections={key:value for key,value in dict(start_page=start_page,max_pages=max_pages,sheet_name=sheet_name,cell_range=cell_range,json_pointer=json_pointer,csv_selection=csv_selection,xml_path=xml_path,yaml_selection=yaml_selection).items() if value is not None}
        if any(value is not None for value in (json_pointer,csv_selection,xml_path,yaml_selection)):
            result=extract(raw,name,'read',dict(start_line=start_line,max_lines=max_lines,**selections))
            result['path']='attachment:'+attachment
            return result
        if Path(name).suffix.lower() in EXTRACTABLE_EXTENSIONS:
            result=DocumentReader().read(raw,name,start_line=start_line,max_lines=max_lines,start_page=start_page,max_pages=max_pages,sheet_name=sheet_name,cell_range=cell_range)
            result['path']='attachment:'+attachment
            return result
        if any(value is not None for value in (start_page,max_pages,sheet_name,cell_range)):raise FileReadError('Selectors require the matching document format')
        result=LocalFiles(self._folder(actor,conversation)).read_text(attachment+'.txt',start_line=start_line,max_lines=max_lines)
        if result['sha256']!=self._row(actor,conversation,attachment)['sha256']:raise FileReadError('Attachment changed')
        result['path']='attachment:'+attachment
        return result

    def search_text(self,actor,conversation,attachment,query,max_matches=12,*,start_page=None,max_pages=None,sheet_name=None,cell_range=None,json_pointer=None,csv_selection=None,xml_path=None,yaml_selection=None):
        raw=self.read_bytes(actor,conversation,attachment)
        name=self._row(actor,conversation,attachment)['original_name']
        path='attachment:'+attachment
        from skyra_file_skills.selection_tools import extract
        selections={key:value for key,value in dict(start_page=start_page,max_pages=max_pages,sheet_name=sheet_name,cell_range=cell_range,json_pointer=json_pointer,csv_selection=csv_selection,xml_path=xml_path,yaml_selection=yaml_selection).items() if value is not None}
        if any(value is not None for value in (json_pointer,csv_selection,xml_path,yaml_selection)):
            result=extract(raw,name,'search',dict(query=query,max_matches=max_matches,**selections))
        elif Path(name).suffix.lower() in EXTRACTABLE_EXTENSIONS:
            result=DocumentReader().search(raw,name,query,max_matches=max_matches,start_page=start_page,max_pages=max_pages,sheet_name=sheet_name,cell_range=cell_range)
        else:
            if any(value is not None for value in (start_page,max_pages,sheet_name,cell_range)):raise FileReadError('Selectors require the matching document format')
            result=LocalFiles(self._folder(actor,conversation)).search_text(attachment+'.txt',query,max_matches=max_matches)
            if result['sha256']!=self._row(actor,conversation,attachment)['sha256']:raise FileReadError('Attachment changed')
        result['path']=path
        for match in result['matches']:match.update(path=path,sha256=result['sha256'])
        result['files_searched']=1
        return result

    def manifest(self,actor,conversation,ids):
        if not isinstance(ids,list) or len(ids)>5 or not all(isinstance(value,str) and ID.fullmatch(value) for value in ids) or len(set(ids))!=len(ids):raise ValueError('Invalid attachments')
        result=[]
        for value in ids:
            row=self.get(actor,conversation,value);self.read_bytes(actor,conversation,value)
            result.append({'id':value,'name':row['original_name'],'size_bytes':row['size_bytes'],'sha256':row['sha256'],'path':'attachment:'+value})
        return result

    def recent_references(self, actor, conversation):
        Conflict, Denied = _exceptions(self.core)
        if isinstance(self.core, CodingStore):
            try:
                return self.core.recent_attachment_references(actor, conversation, limit=5)
            except LocalDenied as e:
                raise Denied(str(e)) from None
        self.core.conversation_project(actor, conversation)
        rows = self.core.db.execute("""SELECT DISTINCT a.* FROM chat_attachments a
            JOIN model_turns t ON t.conversation=a.conversation_id
            JOIN json_each(t.context,'$.project_context.attachments') j ON json_extract(j.value,'$.id')=a.attachment_id
            WHERE a.conversation_id=? AND a.state='ready' ORDER BY a.created_at DESC LIMIT 5""", (conversation,)).fetchall()
        return [{'id': r['attachment_id'], 'name': r['original_name'], 'size_bytes': r['size_bytes'], 'sha256': r['sha256'], 'path': 'attachment:' + r['attachment_id']} for r in rows]
