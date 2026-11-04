---
name: text-code-reading
description: Read and search supported text, source code and text-based data files using bounded line evidence.
---

Use files.list to discover supported files/subfolders, files.search_tree for bounded
project-wide literal matching, files.search_text for one file and files.read_text for
surrounding sections. Listings/searches may be truncated; narrow the directory/query
or request another line range when useful. Never interpret a partial no-hit as absence.
Search identifiers from the request or discovered references; do not assume a particular
client architecture. Include relevant tests/configuration/comments when they explain behavior.
Request additional ranges when truncated and useful; preserve the original objective.

Use returned hashes to identify evidence versions and line numbers for citations. Empty
ranges mean no lines were returned. UTF-8 and BOM-marked UTF-16 are supported; decoding
failures are not permission to guess.  JSON optionally accepts json_pointer on
read/search: empty string for root, /items/0 for an array entry. Escape ~ with ~0 and
/ within keys with ~1; no expressions or wildcards. Use the same pointer and returned
extracted_line for search/read. Cite pointer locators, not source lines. Missing
pointers do not fall back; duplicate keys and excessive nesting fail safely. Selected
subtrees may be partial; inspect json_selection and truncation, then narrow scope.
Sensitive ancestor keys prevent disclosure of descendants. Redacted lines are unavailable and must not be reconstructed.

These tools do not execute files, fetch remote content, write files or read unsupported
binary formats. Host policy controls scope, disclosure, cancellation and budgets.

For CSV read/search, csv_selection accepts start_record (1..10000), max_records
(1..20), columns (up to 25 unique 1-based indexes, maximum 100), delimiter (comma,
semicolon, tab or pipe), and has_header. Defaults are record 1, 10 records, first 25
columns, comma and header present. State has_header=false for headerless input; do
not infer a dialect or header silently. Quoted multiline cells remain one record.
Cite record/column and source line spans; extracted_line is a local evidence offset.
Keep exactly the same selection for search/read follow-up. Missing cells differ from
empty strings, duplicate headers use numeric column identity, and sensitive headers
redact the corresponding cell values. Formula text is never evaluated. Global partial
coverage and selected-window completeness are distinct; inspect warnings/next_record.
Never combine CSV, JSON, worksheet or PDF selectors.

For XML read/search, xml_path=[] selects the root; [2,1] selects the first element
child of the second root child. Positions are 1-based, counting elements only.
xml_selection.children exposes up to 20 direct children with exact paths and
namespace-qualified tags. Follow those paths rather than guessing XPath. Preserve
xml_path and local extracted_line when reading search hits; cite XML locators, not
source lines. Sensitive elements/attributes or name/key/id attributes identifying
secrets protect full descendant subtrees. Missing paths never fall back. DTDs and
entities fail safely; XInclude/schema references are inert. Comments and processing
instructions are omitted. XML selectors cannot combine with other format selectors.

For YAML read/search use yaml_selection={document:1,path:[]} (defaults). Document
numbers are 1-based (at most 20); path segments are exact string mapping keys or
zero-based integer sequence indexes. Preserve selection and extracted_line on
search/read follow-up. Scalars retain spelling/tags (dates are not constructed);
mapping keys must be unique strings. Quote keys YAML resolves as booleans/numbers.
Aliases, anchors, merges, custom/binary tags and mixed format selectors are rejected.
Missing documents/paths never fall back. Sensitive ancestor keys block descendants.
Cite YAML locators and source_line when available; inspect partial coverage before
claiming completeness. YAML here is read-only evidence, never executable configuration.
