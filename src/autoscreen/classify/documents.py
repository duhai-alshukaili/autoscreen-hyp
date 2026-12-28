"""Group the pages of each file into documents. The upload slot is looked at last."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from autoscreen.models import DegreeLevel, DocType, Document, PageType, SourceFile
from autoscreen.verify.compare import PageInput

TYPE_UNCONFIRMED = "type_unconfirmed"
LEVEL_UNCONFIRMED = "level_unconfirmed"
MISFILED = "misfiled"
MULTI = "multi_document_file"
DUPLICATE = "duplicate"

Levels = Mapping[tuple[str, int], frozenset[DegreeLevel]]  # (file id, page) -> HIGH levels
_WITH_LEVEL = {PageType.DEGREE_CERTIFICATE: "CERT", PageType.TRANSCRIPT: "TRANSCRIPT"}


def make_documents(
    files: Sequence[SourceFile],
    pages: Mapping[str, Sequence[PageInput]],
    levels: Levels,
    slot_types: Mapping[str, tuple[DocType, ...]],
) -> tuple[Document, ...]:
    """One or more documents for every file, in file order. Copies are listed, with a flag."""
    out: list[Document] = []
    for file in files:
        own = pages.get(file.duplicate_of or file.file_id, ())
        docs = [_document(file, group, levels) for group in _groups(own, levels)]
        if not docs:
            docs = [
                Document(
                    doc_id=f"{file.file_id}#",
                    file_id=file.file_id,
                    pages=(),
                    doc_type=DocType.UNREADABLE,
                    slot_label=file.slot_label,
                )
            ]
        flags = {DUPLICATE} if file.duplicate_of else set()
        known = {d.doc_type for d in docs} - {DocType.UNKNOWN, DocType.UNREADABLE}
        if len(known) > 1:
            flags.add(MULTI)
        wanted = slot_types.get(file.slot_label or "")
        if wanted and known and not known & set(wanted):
            flags.add(MISFILED)
        out += [d.model_copy(update={"flags": tuple(sorted({*d.flags, *flags}))}) for d in docs]
    return tuple(out)


def _groups(pages: Sequence[PageInput], levels: Levels) -> list[list[PageInput]]:
    groups: list[list[PageInput]] = []
    for page in pages:
        last = groups[-1] if groups else None
        if last and last[-1].doc_type is page.doc_type:
            before = {v for p in last for v in levels.get((p.file_id, p.page), ())}
            here = levels.get((page.file_id, page.page), frozenset())
            # A bachelor's and a master's transcript in one scan are two documents.
            if not before or not here or before & here or page.doc_type not in _WITH_LEVEL:
                last.append(page)
                continue
        groups.append([page])
    return groups


def _document(file: SourceFile, group: Sequence[PageInput], levels: Levels) -> Document:
    kind = group[0].doc_type
    found = {v for p in group for v in levels.get((p.file_id, p.page), ())}
    level = found.pop() if len(found) == 1 else None
    flags = set()
    if any(p.types[0] is not p.types[1] for p in group):
        flags.add(TYPE_UNCONFIRMED)
    doc_type = DocType(kind.value)
    if kind in _WITH_LEVEL:
        if level is None:
            flags.add(LEVEL_UNCONFIRMED)
        else:
            doc_type = DocType(f"{level.value}_{_WITH_LEVEL[kind]}")
    numbers = tuple(p.page for p in group)
    return Document(
        doc_id=f"{file.file_id}#p{numbers[0]}-{numbers[-1]}",
        file_id=file.file_id,
        pages=numbers,
        doc_type=doc_type,
        degree_level=level,
        slot_label=file.slot_label,
        flags=tuple(sorted(flags)),
    )
