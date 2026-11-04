"""One fixed dispatch boundary for structured source and attachment evidence."""
from .readers import FileReadError

SELECTORS=frozenset({'json_pointer','csv_selection','xml_path','yaml_selection'})


def extract(data,name,operation,options):
    if operation not in {'read','search'} or type(options) is not dict:raise FileReadError('Invalid structured operation')
    selectors=set(options)&SELECTORS
    if len(selectors)!=1:raise FileReadError('Exactly one structured selector is required')
    selector=next(iter(selectors))
    allowed={selector,'start_line','max_lines'} if operation=='read' else {selector,'query','max_matches'}
    if set(options)-allowed:raise FileReadError('Mixed or invalid structured options')
    # This registry is fixed application code, never an import path from a prompt.
    from . import structured,csv_reader,xml_reader,yaml_reader
    reader={'json_pointer':structured,'csv_selection':csv_reader,'xml_path':xml_reader,'yaml_selection':yaml_reader}[selector]
    return (reader.read if operation=='read' else reader.search)(data,name,**options)
