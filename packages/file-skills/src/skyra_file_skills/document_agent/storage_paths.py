"""Trusted storage roots use Windows extended paths without truncating identities."""
import os
from pathlib import Path
from .client import DocumentAgentError


def storage_path(root):
    path = Path(root)
    if not path.is_absolute() or '..' in path.parts:
        raise DocumentAgentError('Invalid private storage root')
    if os.name != 'nt':
        return path
    value = str(path)
    if value.startswith('\\\\?\\'):
        return path
    if value.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + value[2:])
    return Path('\\\\?\\' + value)
