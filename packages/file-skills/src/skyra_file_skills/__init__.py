"""Portable skill/tool implementation; hosts supply already-authorized roots."""
from importlib.resources import files
import hashlib
from .readers import LocalFiles, FileReadError, TEXT_EXTENSIONS, DOCUMENT_EXTENSIONS, IMAGE_EXTENSIONS, EXTRACTABLE_EXTENSIONS, safe_name, redact
from .tools import FileTools

VERSION = "0.1.0"

def skill(name: str) -> dict:
    if name not in {"file-understanding", "text-code-reading", "document-reading", "image-text-reading", "document-agent"}:
        raise ValueError("Unknown file skill")
    instructions=files(__package__).joinpath("skills", name, "SKILL.md").read_text(encoding="utf-8")
    if name=='document-agent':
        return {'name':name,'version':VERSION,'instructions':instructions,'instructions_sha256':hashlib.sha256(instructions.encode()).hexdigest(),
                'tools':['documents.capabilities','documents.inspect','documents.read','documents.create','documents.edit','documents.convert','documents.render'],
                'implemented_formats':['.docx'],'requires_host_adapter':True}
    return {"name": name, "version": VERSION,
            "instructions": instructions, "instructions_sha256": hashlib.sha256(instructions.encode()).hexdigest(),
            "tools": ["files.read_text", "files.search_text", "files.list", "files.search_tree"],
            "implemented_formats": sorted(IMAGE_EXTENSIONS if name=="image-text-reading" else DOCUMENT_EXTENSIONS if name=="document-reading" else TEXT_EXTENSIONS if name=="text-code-reading" else TEXT_EXTENSIONS | EXTRACTABLE_EXTENSIONS)}

__all__ = ["LocalFiles", "FileReadError", "FileTools", "skill", "VERSION"]
