"""Explicit reviewed cleanup of old partial uploads; never purge saved evidence."""
import hashlib
import json
import math
from jarvis_core import Conflict
from skyra_file_skills import LocalFiles
from .attachments import AttachmentStore,ID,HASH

MIN_AGE=7*24*60*60
MAX_ITEMS=20


class AttachmentCleanup:
    def __init__(self,core):
        self.core=core
        self.store=AttachmentStore(core)

    def _snapshot(self,actor,chat,before,ids=None,after=''):
        self.core.conversation_project(actor,chat)
        if type(before) not in (int,float) or not math.isfinite(before) or not 0<=before<=self.core.clock()-MIN_AGE:
            raise ValueError('Cleanup requires an explicit cutoff at least seven days old')
        if ids is not None and (not isinstance(ids,list) or not 1<=len(ids)<=MAX_ITEMS or any(not isinstance(value,str) or not ID.fullmatch(value) for value in ids) or len(set(ids))!=len(ids)):
            raise ValueError('Invalid cleanup selection')
        if not isinstance(after,str) or after and not ID.fullmatch(after):raise ValueError('Invalid cleanup cursor')
        folder=self.store._folder(actor,chat)
        query="SELECT * FROM chat_attachments WHERE conversation_id=? AND state IN ('uploading','failed','removed') AND created_at<=? AND attachment_id>?"
        params=[chat,before,after]
        if ids is not None:
            query+=' AND attachment_id IN ('+','.join('?' for _ in ids)+')';params.extend(ids)
        rows=self.core.db.execute(query+' ORDER BY attachment_id LIMIT 201',params).fetchall()
        result=[];last=after;more=False
        for index,row in enumerate(rows):
            if index==200 or len(result)==MAX_ITEMS:more=True;break
            last=row['attachment_id']
            referenced=self.core.db.execute("SELECT 1 FROM model_turns t,json_each(t.context,'$.project_context.attachments') a WHERE t.conversation=? AND json_extract(a.value,'$.id')=? LIMIT 1",(chat,row['attachment_id'])).fetchone()
            if referenced:continue
            path=folder/(row['attachment_id']+'.txt');identity=None
            if path.exists() or path.is_symlink():
                path=LocalFiles(folder)._path(path.name);info=path.stat()
                if info.st_mtime>before:continue
                if info.st_size>1048576:raise ValueError('Unexpected upload size')
                raw=LocalFiles(folder).read_bytes(path.name)
                after=path.stat()
                if (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):raise Conflict('Upload changed during review')
                identity=[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,hashlib.sha256(raw).hexdigest()]
            elif row['state']=='removed':continue
            result.append({'row':dict(row),'file':identity})
        return result,last,more

    @staticmethod
    def _digest(chat,before,rows):
        return hashlib.sha256(json.dumps({'chat':chat,'before':before,'rows':rows},sort_keys=True,separators=(',',':')).encode()).hexdigest()

    def preview(self,actor,chat,after=''):
        before=self.core.clock()-MIN_AGE
        with self.core.transaction():rows,last,more=self._snapshot(actor,chat,before,after=after)
        return {'before':before,'sha256':self._digest(chat,before,rows),'has_more':more,
                'next_after':last if more else '',
                'items':[{'attachment_id':item['row']['attachment_id'],'original_name':item['row']['original_name'],'state':item['row']['state'],'stored_bytes':item['file'][2] if item['file'] else 0} for item in rows]}

    def apply(self,actor,chat,before,ids,sha256):
        if not isinstance(sha256,str) or not HASH.fullmatch(sha256):raise ValueError('Invalid cleanup review')
        with self.core.transaction():
            rows,_,_=self._snapshot(actor,chat,before,ids)
            if len(rows)!=len(ids) or self._digest(chat,before,rows)!=sha256:raise Conflict('Cleanup review changed; review again')
            project=self.core.conversation_project(actor,chat)
            for item in rows:
                row=item['row']
                self.core.db.execute("UPDATE chat_attachments SET state='removed' WHERE attachment_id=?",(row['attachment_id'],))
                if row['state']!='removed':self.core._event(project,'attachment.removed',row['attachment_id'])
        # Tombstones commit first. A failed unlink is visible and can be reviewed again.
        removed=[];pending=[];folder=self.store._folder(actor,chat)
        for item in rows:
            attachment=item['row']['attachment_id']
            try:
                if item['file'] is not None:
                    path=LocalFiles(folder)._path(attachment+'.txt');info=path.stat()
                    current=[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,hashlib.sha256(LocalFiles(folder).read_bytes(path.name)).hexdigest()]
                    if current!=item['file']:raise Conflict('Original changed before cleanup')
                    path.unlink()
                removed.append(attachment)
            except (OSError,ValueError):pending.append(attachment)
        return {'removed':removed,'pending':pending}
