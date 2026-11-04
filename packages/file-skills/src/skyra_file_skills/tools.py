"""Host-bound tool registry. Revalidate authority before every tool operation."""
from pathlib import Path
from .readers import LocalFiles, FileReadError, EXTRACTABLE_EXTENSIONS

class FileTools:
    def __init__(self, source: LocalFiles, authorize):
        if not callable(authorize):raise ValueError('Host authorization callback required')
        self.source=source;self.authorize=authorize

    def execute(self, tool: str, arguments: dict) -> dict:
        allowed={'files.read_text':{'path','start_line','max_lines','start_page','max_pages','sheet_name','cell_range','json_pointer','csv_selection','xml_path','yaml_selection'},
                 'files.search_text':{'path','query','max_matches','start_page','max_pages','sheet_name','cell_range','json_pointer','csv_selection','xml_path','yaml_selection'},
                 'files.list':{'path'},'files.search_tree':{'path','query'}}
        if tool not in allowed or type(arguments) is not dict or set(arguments)-allowed[tool] or 'path' not in arguments:
            raise FileReadError('Invalid file tool request')
        path=arguments['path']
        if not isinstance(path,str):raise FileReadError('Invalid file tool path')
        if self.authorize(tool,path) is not True:raise FileReadError('File access denied')
        options={key:value for key,value in arguments.items() if key!='path'}
        if tool=='files.search_text' and 'query' not in options:raise FileReadError('Search query required')
        operation={'files.read_text':self.source.read_text,'files.search_text':self.source.search_text,
                   'files.list':self.source.list_files,'files.search_tree':self.source.search_tree}[tool]
        if tool=='files.search_tree' and 'query' not in options:raise FileReadError('Search query required')
        from .selection_tools import SELECTORS,extract
        if tool in {'files.read_text','files.search_text'} and set(options)&SELECTORS:
            result=extract(self.source.read_bytes(path),path,'read' if tool=='files.read_text' else 'search',options)
        elif tool in {'files.read_text','files.search_text'} and self.source.include_documents and Path(path).suffix.lower() in EXTRACTABLE_EXTENSIONS:
            from .documents import DocumentReader
            reader=DocumentReader()
            operation=reader.read if tool=='files.read_text' else reader.search
            result=operation(self.source.read_bytes(path),path,**options)
        else:
            if any(field in options for field in ('start_page','max_pages','sheet_name','cell_range','json_pointer','csv_selection','xml_path','yaml_selection')):raise FileReadError('Selection requires the matching document format')
            result=operation(path=path,**options) if tool in {'files.list','files.search_tree'} else operation(path,**options)
        # A revocation during I/O must not disclose the result to the caller.
        if self.authorize(tool,path) is not True:raise FileReadError('File access revoked')
        return result
