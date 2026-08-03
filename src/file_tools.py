"""File system and document generation tools for Apex Agent.

All operations are strictly scoped to WORK_AREA_ROOT/sessions/<session_id>/.
Path traversal (../) is rejected at the boundary check.

Generated documents use the Accenture visual brand:
  Primary:   #A100FF   (Accenture purple)
  Dark:      #460073   (headings, accents)
  Mid:       #7500C0   (secondary elements)
  Light bg:  #F7F0FF   (tinted backgrounds)
  Text:      #1A1A1A   (body copy)

Folder layout (auto-created on first access):
  work-area/sessions/<session_id>/
    generated/     — docx, pptx, xlsx, html, md, csv, txt produced by the agent
    scratch/       — intermediate files during multi-step tasks
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

WORK_AREA_ROOT = Path("/home/idmbe/apex-agent/work-area/sessions")
_MAX_INLINE_BYTES = 2_000_000  # 2 MB read-inline cap
_DEFAULT_READ_LINES = 400      # default line-window for read_file (keeps context small)

# Accenture brand palette
_AC_PURPLE   = "A100FF"
_AC_DARK     = "460073"
_AC_MID      = "7500C0"
_AC_LIGHT_BG = "F7F0FF"
_AC_TEXT     = "1A1A1A"
_AC_GRAY     = "E8E8E8"
_AC_WHITE    = "FFFFFF"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _session_root(session_id: str, create: bool = False) -> Path:
    """Return the session folder path. Only materializes it (with generated/ +
    scratch/) when create=True. Reads pass create=False, so a session's directory
    exists on disk ONLY once it has actually produced output — opening/listing an
    empty session never leaves a stray folder behind."""
    if not session_id or "/" in str(session_id) or ".." in str(session_id):
        raise ValueError("Invalid session_id")
    root = WORK_AREA_ROOT / str(session_id)
    if create:
        root.mkdir(parents=True, exist_ok=True)
        (root / "generated").mkdir(exist_ok=True)   # agent output
        (root / "scratch").mkdir(exist_ok=True)      # working files
        (root / "input").mkdir(exist_ok=True)        # user-uploaded attachments
    return root


def _safe_path(session_id: str, rel_path: str, create: bool = False) -> Path:
    """Resolve rel_path inside the session root; raise ValueError if it escapes.
    create=True materializes the session root first (for write operations)."""
    root = _session_root(session_id, create=create)
    root_resolved = root.resolve()
    target = (root / (rel_path or "")).resolve()
    if not str(target).startswith(str(root_resolved)):
        raise ValueError(f"Path escapes session root: {rel_path!r}")
    return target


def _dl_url(session_id: str, rel: str) -> str:
    return f"/api/files/{session_id}/{rel}"


def _safe_name(filename: str, ext: str) -> str:
    """Sanitize a filename to be ASCII + URL-safe (no spaces — the download relay's
    URL-encoding turns spaces into '+' which breaks path lookup) and ensure the ext."""
    name = re.sub(r'[^A-Za-z0-9._-]', '_', (filename or '').strip())
    name = re.sub(r'_+', '_', name).strip('_').lstrip('.') or "output"
    if not name.lower().endswith(f".{ext}"):
        name = f"{name}.{ext}"
    return name


# ── File operations ───────────────────────────────────────────────────────────

def list_directory(session_id: str, path: str = "") -> dict:
    """List files and directories in the session workspace (never creates it)."""
    try:
        root = _session_root(session_id, create=False)
        target = _safe_path(session_id, path, create=False)
        if not target.exists():
            # Root OR a standard folder (generated/scratch/input) not yet materialized →
            # empty, not an error (so the UI can open generated/ even on a fresh chat).
            if not path or path.strip("/") in ("generated", "scratch", "input"):
                return {"session_id": session_id, "listing_path": path or "/",
                        "entries": [], "count": 0}
            return {"error": f"Path not found: {path}"}
        entries: list[dict] = []
        for item in sorted(target.iterdir()):
            stat = item.stat()
            rel = str(item.relative_to(root))
            entries.append({
                "name": item.name,
                "type": "directory" if item.is_dir() else "file",
                "size": stat.st_size if item.is_file() else None,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()[:19],
                "path": rel,
                **({"download_url": _dl_url(session_id, rel)} if item.is_file() else {}),
            })
        return {
            "session_id": session_id,
            "listing_path": path or "/",
            "entries": entries,
            "count": len(entries),
        }
    except ValueError as exc:
        return {"error": str(exc)}


def read_file(session_id: str, path: str,
              offset: int = 0, limit: int = 0) -> dict:
    """Read a text file from the session workspace.

    For LARGE files, read a window instead of the whole thing — this keeps the
    context window small:
      - offset : 1-based first line to return (default: 1).
      - limit  : number of lines to return (default: a safe cap).
    When neither is given and the file is long, only the head is returned with a
    ``truncated`` flag — use offset/limit or search_file to target what you need,
    rather than pulling thousands of lines through your context.
    """
    try:
        target = _safe_path(session_id, path)
        if not target.exists():
            return {"error": f"File not found: {path}"}
        if not target.is_file():
            return {"error": f"Not a file: {path}"}
        size = target.stat().st_size
        if size > _MAX_INLINE_BYTES and (offset or limit):
            pass  # windowed reads of huge files are fine — we slice line-wise below
        elif size > _MAX_INLINE_BYTES:
            return {
                "error": f"File too large to read whole ({size:,} bytes). "
                         f"Pass offset/limit to read a window, or use search_file.",
                "download_url": _dl_url(session_id, path),
            }
        try:
            with target.open("r", encoding="utf-8") as fh:
                all_lines = fh.readlines()
        except UnicodeDecodeError:
            return {
                "error": "Binary file — use the download URL to retrieve it.",
                "download_url": _dl_url(session_id, path),
            }
        total = len(all_lines)
        start = max(1, offset or 1)
        if limit and limit > 0:
            count = limit
        elif offset:
            count = _DEFAULT_READ_LINES
        else:
            count = _DEFAULT_READ_LINES if total > _DEFAULT_READ_LINES else total
        end = min(total, start - 1 + count)
        window = all_lines[start - 1:end]
        content = "".join(window)
        truncated = end < total or start > 1
        return {
            "path": path,
            "size": size,
            "total_lines": total,
            "start_line": start,
            "end_line": end,
            "content": content,
            "truncated": truncated,
            **({"note": f"Showing lines {start}-{end} of {total}. "
                        f"Use offset/limit or search_file for the rest."}
               if truncated else {}),
        }
    except ValueError as exc:
        return {"error": str(exc)}


def search_file(session_id: str, path: str, pattern: str,
                regex: bool = False, ignore_case: bool = True,
                max_matches: int = 200, context: int = 0) -> dict:
    """Grep for a pattern inside a workspace file (or recursively in a folder).

    Returns only the matching lines with their line numbers — never the whole
    file. This is how you locate the spot to change in a huge extracted file
    without loading it into context. ``path`` may be a single file or a
    directory (searched recursively). ``context`` adds N lines around each hit.
    """
    try:
        root = _session_root(session_id, create=False)
        target = _safe_path(session_id, path or "", create=False)
        if not target.exists():
            return {"error": f"Path not found: {path}"}
        try:
            rx = re.compile(pattern if regex else re.escape(pattern),
                            re.IGNORECASE if ignore_case else 0)
        except re.error as exc:
            return {"error": f"Bad regex: {exc}"}

        files = [target] if target.is_file() else [
            p for p in sorted(target.rglob("*")) if p.is_file()
        ]
        matches: list[dict] = []
        scanned = 0
        for fp in files:
            if len(matches) >= max_matches:
                break
            try:
                if fp.stat().st_size > _MAX_INLINE_BYTES * 8:
                    continue
                lines = fp.read_text(encoding="utf-8").splitlines()
            except (UnicodeDecodeError, OSError):
                continue
            scanned += 1
            rel = str(fp.relative_to(root))
            for i, ln in enumerate(lines):
                if rx.search(ln):
                    hit = {"file": rel, "line": i + 1, "text": ln[:400]}
                    if context > 0:
                        lo = max(0, i - context)
                        hi = min(len(lines), i + context + 1)
                        hit["context"] = [
                            {"line": lo + k + 1, "text": lines[lo + k][:400]}
                            for k in range(hi - lo)
                        ]
                    matches.append(hit)
                    if len(matches) >= max_matches:
                        break
        return {
            "ok": True,
            "pattern": pattern,
            "files_scanned": scanned,
            "count": len(matches),
            "truncated": len(matches) >= max_matches,
            "matches": matches,
        }
    except ValueError as exc:
        return {"error": str(exc)}


def edit_file(session_id: str, path: str, old_string: str, new_string: str,
              replace_all: bool = False) -> dict:
    """Apply an exact find-and-replace to a workspace file, SERVER-SIDE.

    The file is read, edited, and written back on the server — only the small
    ``old_string`` / ``new_string`` cross your context, never the file itself.
    This is what lets you modify a 42,000-line package by carrying just the diff.

    ``old_string`` must match EXACTLY (whitespace included) and, unless
    ``replace_all`` is true, must be UNIQUE in the file — otherwise the edit is
    rejected as ambiguous (add surrounding lines to disambiguate).
    """
    try:
        target = _safe_path(session_id, path)
        if not target.exists():
            return {"error": f"File not found: {path}"}
        if not target.is_file():
            return {"error": f"Not a file: {path}"}
        if not old_string:
            return {"error": "old_string must be non-empty."}
        if old_string == new_string:
            return {"error": "old_string and new_string are identical — nothing to do."}
        try:
            content = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {"error": "Binary file — cannot edit as text."}
        occurrences = content.count(old_string)
        if occurrences == 0:
            return {"error": "old_string not found. It must match the file exactly, "
                             "including whitespace. Use search_file to check the exact text."}
        if occurrences > 1 and not replace_all:
            return {"error": f"old_string appears {occurrences} times — ambiguous. "
                             f"Add surrounding lines to make it unique, or pass replace_all=true."}
        new_content = content.replace(old_string, new_string)
        target.write_text(new_content, encoding="utf-8")
        # locate the first change for a small preview
        idx = new_content.find(new_string)
        p_start = max(0, idx - 200)
        p_end = min(len(new_content), idx + len(new_string) + 200)
        return {
            "ok": True,
            "path": path,
            "replacements": occurrences if replace_all else 1,
            "size": target.stat().st_size,
            "download_url": _dl_url(session_id, path),
            "preview_around_change": new_content[p_start:p_end],
        }
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Edit failed: {exc}"}


def write_file(session_id: str, path: str, content: str,
               append: bool = False) -> dict:
    """Write or append text to a file in the session workspace."""
    try:
        target = _safe_path(session_id, path, create=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8") as fh:
            fh.write(content)
        out = {
            "ok": True,
            "path": path,
            "size": target.stat().st_size,
            "download_url": _dl_url(session_id, path),
        }
        # Auto syntax-check code files (best-effort) so bad code is caught at write time.
        if not append:
            try:
                import code_check as _cc
                ext = path.rsplit(".", 1)[-1] if "." in path else ""
                lang = _cc.lang_for_ext(ext)
                if lang:
                    out["syntax"] = _cc.check_syntax(content, lang)
            except Exception:
                pass
        return out
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Write failed: {exc}"}


def delete_file(session_id: str, path: str) -> dict:
    """Delete a file from the session workspace (agent-facing; files only)."""
    try:
        target = _safe_path(session_id, path)
        if not target.exists():
            return {"error": f"File not found: {path}"}
        if target.is_dir():
            return {"error": "Cannot delete directories — specify a file path."}
        target.unlink()
        return {"ok": True, "deleted": path}
    except ValueError as exc:
        return {"error": str(exc)}


# ── Explorer operations (file OR folder) ──────────────────────────────────────

def _bare_name(name: str) -> str:
    """Validate a rename target is a single, safe path segment."""
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"Invalid name: {name!r}")
    return name


def _dedupe(target: Path) -> Path:
    """Return a non-colliding path by appending a URL-safe '_copy' / '_copyN' suffix
    (no spaces/parens — those break the download relay's URL lookup)."""
    stem, suffix, parent = target.stem, target.suffix, target.parent
    i = 1
    while True:
        label = "_copy" if i == 1 else f"_copy{i}"
        cand = parent / f"{stem}{label}{suffix}"
        if not cand.exists():
            return cand
        i += 1


def make_directory(session_id: str, path: str) -> dict:
    """Create a folder (and any parents) in the session workspace."""
    try:
        target = _safe_path(session_id, path, create=True)
        root = _session_root(session_id, create=True).resolve()
        if target == root:
            return {"error": "Cannot create the session root."}
        target.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "path": str(target.relative_to(root)), "type": "directory"}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Create folder failed: {exc}"}


def rename_path(session_id: str, path: str, new_name: str) -> dict:
    """Rename a file or folder in place (same parent)."""
    try:
        src = _safe_path(session_id, path)
        root = _session_root(session_id).resolve()
        if src == root:
            return {"error": "Cannot rename the session root."}
        if not src.exists():
            return {"error": f"Not found: {path}"}
        nm = _bare_name(new_name)
        dst = src.parent / nm
        if dst.exists():
            return {"error": f"'{nm}' already exists here."}
        src.rename(dst)
        return {"ok": True, "path": str(dst.relative_to(root)),
                "type": "directory" if dst.is_dir() else "file"}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Rename failed: {exc}"}


def move_path(session_id: str, src: str, dest_dir: str) -> dict:
    """Move a file or folder into dest_dir (created if missing)."""
    try:
        s = _safe_path(session_id, src)
        d = _safe_path(session_id, dest_dir)
        root = _session_root(session_id).resolve()
        if s == root:
            return {"error": "Cannot move the session root."}
        if not s.exists():
            return {"error": f"Source not found: {src}"}
        d.mkdir(parents=True, exist_ok=True)
        if not d.is_dir():
            return {"error": f"Destination is not a folder: {dest_dir}"}
        if s.is_dir() and (d == s or str(d).startswith(str(s) + "/")):
            return {"error": "Cannot move a folder into itself."}
        target = d / s.name
        if target.exists():
            return {"error": f"'{s.name}' already exists in the destination."}
        shutil.move(str(s), str(target))
        return {"ok": True, "path": str(target.relative_to(root))}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Move failed: {exc}"}


def copy_path(session_id: str, src: str, dest_dir: str) -> dict:
    """Copy a file or folder into dest_dir (auto-suffixes on name collision)."""
    try:
        s = _safe_path(session_id, src)
        d = _safe_path(session_id, dest_dir)
        root = _session_root(session_id).resolve()
        if not s.exists():
            return {"error": f"Source not found: {src}"}
        d.mkdir(parents=True, exist_ok=True)
        if not d.is_dir():
            return {"error": f"Destination is not a folder: {dest_dir}"}
        if s.is_dir() and (d == s or str(d).startswith(str(s) + "/")):
            return {"error": "Cannot copy a folder into itself."}
        target = d / s.name
        if target.exists():
            target = _dedupe(target)
        if s.is_dir():
            shutil.copytree(str(s), str(target))
        else:
            shutil.copy2(str(s), str(target))
        return {"ok": True, "path": str(target.relative_to(root))}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Copy failed: {exc}"}


def delete_path(session_id: str, path: str) -> dict:
    """Delete a file OR folder (folders are removed recursively). Explorer-facing."""
    try:
        target = _safe_path(session_id, path)
        root = _session_root(session_id).resolve()
        if target == root:
            return {"error": "Cannot delete the session root."}
        if not target.exists():
            return {"error": f"Not found: {path}"}
        if target.is_dir():
            shutil.rmtree(target)
            return {"ok": True, "deleted": path, "type": "directory"}
        target.unlink()
        return {"ok": True, "deleted": path, "type": "file"}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Delete failed: {exc}"}


# ── Shared: XML-safe text (prevents "Word found unreadable content") ──────────

_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _xml_safe(s) -> str:
    """Strip characters illegal in OOXML/XML — the #1 cause of corrupt docx/pptx.
    Keeps tab, newline, CR. Everything written into Office files goes through this."""
    if s is None:
        return ""
    return _BAD_XML.sub("", str(s))


def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ── DOCX (Accenture themed, schema-safe) ──────────────────────────────────────

def _shade_cell(cell, fill_hex):
    """Set a table-cell background with a schema-correct <w:shd> (dedup + append).
    Wrong <w:shd> placement is the classic 'unreadable content' trigger — this
    removes any existing shd then appends, keeping CT_TcPr child order valid."""
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:shd")):
        tcPr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tcPr.append(shd)


def _apply_doc_theme(doc):
    """Brand the built-in styles (safe — no manual XML)."""
    from docx.shared import Pt, RGBColor
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor(*_hex_to_rgb(_AC_TEXT))
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15
    for name, sz, color, before, after in [
        ("Heading 1", 17, _AC_DARK,   16, 6),
        ("Heading 2", 14, _AC_PURPLE, 12, 4),
        ("Heading 3", 12, _AC_MID,    10, 3),
    ]:
        try:
            st = doc.styles[name]
            st.font.name = "Calibri"
            st.font.size = Pt(sz)
            st.font.bold = True
            st.font.color.rgb = RGBColor(*_hex_to_rgb(color))
            st.paragraph_format.space_before = Pt(before)
            st.paragraph_format.space_after = Pt(after)
        except KeyError:
            pass
    return doc


def _docx_banner(doc, title, subtitle=""):
    """Accenture header band — a full-width purple cell with the white title,
    then a subtitle line inside it, then a date line. Uses cell shading (reliable)."""
    from docx.shared import Pt, RGBColor
    from docx.enum.table import WD_TABLE_ALIGNMENT
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.rows[0].cells[0]
    _shade_cell(cell, _AC_PURPLE)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(_xml_safe(title))
    r.font.size = Pt(24)
    r.font.bold = True
    r.font.color.rgb = RGBColor(255, 255, 255)
    r.font.name = "Calibri"
    if subtitle:
        sp = cell.add_paragraph()
        sp.paragraph_format.space_after = Pt(8)
        sr = sp.add_run(_xml_safe(subtitle))
        sr.font.size = Pt(12)
        sr.italic = True
        sr.font.color.rgb = RGBColor(*_hex_to_rgb(_AC_LIGHT_BG))
        sr.font.name = "Calibri"
    dp = doc.add_paragraph()
    dr = dp.add_run(datetime.now().strftime("%B %d, %Y"))
    dr.font.size = Pt(9)
    dr.italic = True
    dr.font.color.rgb = RGBColor(120, 120, 120)
    doc.add_paragraph()


def _docx_add_table(doc, headers, rows):
    from docx.shared import Pt, RGBColor
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    headers = [_xml_safe(str(h)) for h in headers]
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = t.rows[0].cells
    for i, h in enumerate(headers):
        _shade_cell(hdr[i], _AC_PURPLE)
        para = hdr[i].paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = para.add_run(h)
        run.font.bold = True
        run.font.size = Pt(10)
        run.font.color.rgb = RGBColor(255, 255, 255)
        run.font.name = "Calibri"
    for ri, row_data in enumerate(rows):
        cells = t.add_row().cells
        for i in range(len(headers)):
            val = row_data[i] if i < len(row_data) else ""
            if ri % 2 == 1:
                _shade_cell(cells[i], _AC_LIGHT_BG)
            para = cells[i].paragraphs[0]
            run = para.add_run(_xml_safe(str(val)))
            run.font.size = Pt(10)
            run.font.name = "Calibri"
    doc.add_paragraph()
    return t


def _docx_from_dict(content):
    from docx import Document
    doc = Document()
    _apply_doc_theme(doc)
    _docx_banner(doc, content.get("title", "Document"), content.get("subtitle", ""))
    for sec in content.get("sections", []):
        lvl = max(1, min(3, sec.get("level", 2)))
        if sec.get("heading"):
            doc.add_heading(_xml_safe(sec["heading"]), level=lvl)
        if sec.get("body"):
            for para in str(sec["body"]).split("\n"):
                if para.strip():
                    doc.add_paragraph(_xml_safe(para.strip()))
        for b in sec.get("bullets", []):
            doc.add_paragraph(_xml_safe(str(b)), style="List Bullet")
        tbl = sec.get("table")
        if tbl and tbl.get("headers") and tbl.get("rows"):
            _docx_add_table(doc, tbl["headers"], tbl["rows"])
    return doc


def _docx_from_string(content, title="", subtitle=""):
    from docx import Document
    doc = Document()
    _apply_doc_theme(doc)
    lines = content.split("\n")
    if not title:
        for ln in lines:
            if ln.strip():
                if ln.strip().startswith("# "):
                    title = ln.strip()[2:]
                    lines.remove(ln)
                break
    if title:
        _docx_banner(doc, title, subtitle)

    def _is_row(s):
        return s.startswith("|") and s.endswith("|")

    def _cells(r):
        return [c.strip() for c in r.strip().strip("|").split("|")]

    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if _is_row(s):
            block = []
            while i < len(lines) and _is_row(lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            headers = _cells(block[0]) if block else []
            body = [_cells(r) for r in block[1:]
                    if not re.match(r"^\|?[\s\-:|]+\|?$", r)]
            if headers:
                _docx_add_table(doc, headers, body)
            continue
        if s.startswith("### "):
            doc.add_heading(_xml_safe(s[4:]), level=3)
        elif s.startswith("## "):
            doc.add_heading(_xml_safe(s[3:]), level=2)
        elif s.startswith("# "):
            doc.add_heading(_xml_safe(s[2:]), level=1)
        elif s.startswith(("- ", "* ")):
            doc.add_paragraph(_xml_safe(s[2:]), style="List Bullet")
        elif re.match(r"^\d+\.\s", s):
            doc.add_paragraph(_xml_safe(re.sub(r"^\d+\.\s", "", s)), style="List Number")
        elif s == "---":
            doc.add_paragraph()
        elif s:
            doc.add_paragraph(_xml_safe(s))
        i += 1
    return doc


# ── PPTX (Accenture themed, 16:9, footer + slide numbers) ─────────────────────

def _pptx_setup(prs):
    from pptx.util import Inches
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)


def _rect(slide, x, y, w, h, fill_hex):
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor(*_hex_to_rgb(fill_hex))
    sh.line.fill.background()
    try:
        sh.shadow.inherit = False
    except Exception:
        pass
    return sh


def _txt(slide, x, y, w, h):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tb.text_frame.word_wrap = True
    return tb


def _ac_title_slide(prs, title, subtitle=""):
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    sw, sh = prs.slide_width, prs.slide_height
    _rect(slide, Inches(0), Inches(0), Inches(0.45), sh, _AC_PURPLE)
    _rect(slide, Inches(0), sh - Inches(1.4), sw, Inches(1.4), _AC_DARK)
    tb = _txt(slide, Inches(0.9), Inches(2.4), sw - Inches(1.8), Inches(2.0))
    tf = tb.text_frame
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    r = p.add_run()
    r.text = _xml_safe(title)
    r.font.size = Pt(40)
    r.font.bold = True
    r.font.name = "Calibri"
    r.font.color.rgb = RGBColor(*_hex_to_rgb(_AC_DARK))
    _rect(slide, Inches(0.95), Inches(3.62), Inches(1.7), Inches(0.06), _AC_PURPLE)
    if subtitle:
        sp = tf.add_paragraph()
        sp.alignment = PP_ALIGN.LEFT
        sp.space_before = Pt(14)
        sr = sp.add_run()
        sr.text = _xml_safe(subtitle)
        sr.font.size = Pt(18)
        sr.italic = True
        sr.font.name = "Calibri"
        sr.font.color.rgb = RGBColor(*_hex_to_rgb(_AC_MID))
    fb = _txt(slide, Inches(0.9), sh - Inches(1.12), sw - Inches(1.8), Inches(0.8))
    fr = fb.text_frame.paragraphs[0].add_run()
    fr.text = "Accenture   ·   " + datetime.now().strftime("%B %Y")
    fr.font.size = Pt(12)
    fr.font.name = "Calibri"
    fr.font.color.rgb = RGBColor(255, 255, 255)
    return slide


def _ac_content_slide(prs, title, body="", bullets=None, idx=0):
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    sw, sh = prs.slide_width, prs.slide_height
    _rect(slide, Inches(0), Inches(0), Inches(0.22), sh, _AC_PURPLE)
    _rect(slide, Inches(0.22), Inches(0), sw - Inches(0.22), Inches(1.05), _AC_DARK)
    tb = _txt(slide, Inches(0.55), Inches(0.2), sw - Inches(1.0), Inches(0.68))
    tp = tb.text_frame.paragraphs[0]
    tr = tp.add_run()
    tr.text = _xml_safe(title)
    tr.font.size = Pt(24)
    tr.font.bold = True
    tr.font.name = "Calibri"
    tr.font.color.rgb = RGBColor(255, 255, 255)
    cb = _txt(slide, Inches(0.7), Inches(1.5), sw - Inches(1.3), sh - Inches(2.2))
    ctf = cb.text_frame
    ctf.word_wrap = True
    items = bullets if bullets else (
        [l for l in str(body).split("\n") if l.strip()] if body else [])
    first = True
    for it in items:
        para = ctf.paragraphs[0] if first else ctf.add_paragraph()
        first = False
        para.space_after = Pt(10)
        if bullets:
            b0 = para.add_run()
            b0.text = "•  "
            b0.font.size = Pt(16)
            b0.font.bold = True
            b0.font.name = "Calibri"
            b0.font.color.rgb = RGBColor(*_hex_to_rgb(_AC_PURPLE))
        rr = para.add_run()
        rr.text = _xml_safe(str(it))
        rr.font.size = Pt(16)
        rr.font.name = "Calibri"
        rr.font.color.rgb = RGBColor(*_hex_to_rgb(_AC_TEXT))
    _rect(slide, Inches(0.22), sh - Inches(0.34), sw - Inches(0.22), Inches(0.02), _AC_GRAY)
    fb = _txt(slide, Inches(0.55), sh - Inches(0.42), sw - Inches(2.0), Inches(0.3))
    fr = fb.text_frame.paragraphs[0].add_run()
    fr.text = "Accenture"
    fr.font.size = Pt(9)
    fr.font.name = "Calibri"
    fr.font.color.rgb = RGBColor(150, 150, 150)
    nb = _txt(slide, sw - Inches(1.3), sh - Inches(0.42), Inches(0.9), Inches(0.3))
    npg = nb.text_frame.paragraphs[0]
    npg.alignment = PP_ALIGN.RIGHT
    nr = npg.add_run()
    nr.text = str(idx)
    nr.font.size = Pt(9)
    nr.font.name = "Calibri"
    nr.font.color.rgb = RGBColor(150, 150, 150)
    return slide


def _pptx_from_dict(content):
    from pptx import Presentation
    prs = Presentation()
    _pptx_setup(prs)
    _ac_title_slide(prs, content.get("title", "Presentation"), content.get("subtitle", ""))
    n = 1
    for s in content.get("slides", []):
        n += 1
        _ac_content_slide(prs, s.get("title", ""), body=s.get("content", ""),
                          bullets=s.get("bullets"), idx=n)
    return prs


def _pptx_from_string(content, title="", subtitle=""):
    from pptx import Presentation
    prs = Presentation()
    _pptx_setup(prs)
    if not title:
        for ln in content.split("\n"):
            if ln.strip().startswith("# "):
                title = ln.strip()[2:]
                break
    _ac_title_slide(prs, title or "Presentation", subtitle)
    n = 1
    for chunk in content.split("\n---\n"):
        lines = [l.strip() for l in chunk.strip().split("\n") if l.strip()]
        if not lines:
            continue
        stitle = lines[0].lstrip("#").strip()
        bullets = [re.sub(r"^[-*•]\s*", "", l) for l in lines[1:]]
        n += 1
        _ac_content_slide(prs, stitle, bullets=bullets if bullets else None, idx=n)
    return prs


# ── XLSX (Accenture themed: title row, banded rows, freeze panes) ─────────────

def _xlsx_style_sheet(ws, headers, rows, title=None):
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    headers = [_xml_safe(str(h)) for h in (headers or [])]
    ncols = len(headers) if headers else (len(rows[0]) if rows else 1)
    thin = Side(style="thin", color=_AC_GRAY)
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    r0 = 1
    if title:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
        c = ws.cell(row=1, column=1, value=_xml_safe(title))
        c.fill = PatternFill("solid", fgColor=_AC_DARK)
        c.font = Font(bold=True, color=_AC_WHITE, name="Calibri", size=13)
        c.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 26
        r0 = 2
    if headers:
        for ci, h in enumerate(headers, 1):
            c = ws.cell(row=r0, column=ci, value=h)
            c.fill = PatternFill("solid", fgColor=_AC_PURPLE)
            c.font = Font(bold=True, color=_AC_WHITE, name="Calibri", size=11)
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border
        ws.row_dimensions[r0].height = 20
    light = PatternFill("solid", fgColor=_AC_LIGHT_BG)
    for ri, row in enumerate(rows):
        er = r0 + 1 + ri
        for ci in range(ncols):
            val = row[ci] if ci < len(row) else ""
            is_num = isinstance(val, (int, float)) and not isinstance(val, bool)
            c = ws.cell(row=er, column=ci + 1, value=val if is_num else _xml_safe(str(val)))
            c.font = Font(name="Calibri", size=10, color=_AC_TEXT)
            c.border = border
            c.alignment = Alignment(horizontal="right" if is_num else "left", vertical="center")
            if is_num and isinstance(val, int) and abs(val) >= 1000:
                c.number_format = "#,##0"
            if ri % 2 == 1:
                c.fill = light
    for ci in range(1, ncols + 1):
        maxlen = len(headers[ci - 1]) if headers and ci - 1 < len(headers) else 8
        for row in rows:
            if ci - 1 < len(row):
                maxlen = max(maxlen, len(str(row[ci - 1])))
        ws.column_dimensions[get_column_letter(ci)].width = min(max(maxlen + 3, 10), 45)
    if headers:
        ws.freeze_panes = ws.cell(row=r0 + 1, column=1)


def _safe_sheet_title(name, used) -> str:
    """Excel tab titles forbid \\ / ? * [ ] : and >31 chars; must be unique."""
    t = re.sub(r"[\\/?*\[\]:]", "_", _xml_safe(str(name or "Sheet"))).strip()[:31] or "Sheet"
    base = t
    i = 1
    while t.lower() in used:
        suffix = f" ({i})"
        t = base[:31 - len(suffix)] + suffix
        i += 1
    used.add(t.lower())
    return t


def _xlsx_from_dict(content):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    used_titles: set = set()
    for sd in content.get("sheets", []):
        ws = wb.create_sheet(_safe_sheet_title(sd.get("name") or "Sheet", used_titles))
        _xlsx_style_sheet(ws, sd.get("headers", []), sd.get("rows", []),
                          title=sd.get("title") or sd.get("name"))
    if not wb.sheetnames:
        wb.create_sheet("Sheet1")
    return wb


def _xlsx_from_string(content):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    rows = [[c.strip() for c in line.split(",")]
            for line in content.strip().split("\n") if line.strip()]
    if rows:
        def _coerce(v):
            if re.match(r"^-?\d+$", v):
                return int(v)
            if re.match(r"^-?\d*\.\d+$", v):
                return float(v)
            return v
        headers = rows[0]
        body = [[_coerce(x) for x in r] for r in rows[1:]]
        _xlsx_style_sheet(ws, headers, body, title=None)
    return wb


# ── HTML (Accenture themed) ───────────────────────────────────────────────────

_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  :root {{
    --ac-purple:   #A100FF;
    --ac-dark:     #460073;
    --ac-mid:      #7500C0;
    --ac-light-bg: #F7F0FF;
    --ac-text:     #1A1A1A;
    --ac-gray:     #E8E8E8;
    --ac-white:    #FFFFFF;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Graphik", "Calibri", "Helvetica Neue", Helvetica, Arial, sans-serif;
    font-size: 14px;
    color: var(--ac-text);
    background: #FAFAFA;
    line-height: 1.65;
  }}
  /* Header */
  .ac-header {{
    background: var(--ac-dark);
    padding: 0;
    display: flex;
    align-items: stretch;
    min-height: 72px;
  }}
  .ac-header-bar {{
    width: 8px;
    background: var(--ac-purple);
    flex-shrink: 0;
  }}
  .ac-header-inner {{
    padding: 18px 32px;
    flex: 1;
  }}
  .ac-header h1 {{
    color: var(--ac-white);
    font-size: 22px;
    font-weight: 700;
    letter-spacing: -0.3px;
  }}
  .ac-header .subtitle {{
    color: rgba(255,255,255,0.7);
    font-size: 13px;
    margin-top: 4px;
    font-style: italic;
  }}
  .ac-header .dateline {{
    color: rgba(255,255,255,0.5);
    font-size: 11px;
    margin-top: 6px;
  }}
  /* Main layout */
  .ac-container {{
    max-width: 960px;
    margin: 32px auto;
    padding: 0 24px 64px;
  }}
  /* Section */
  .ac-section {{
    margin-bottom: 40px;
  }}
  h2 {{
    color: var(--ac-dark);
    font-size: 18px;
    font-weight: 700;
    border-left: 4px solid var(--ac-purple);
    padding-left: 12px;
    margin: 32px 0 12px;
  }}
  h3 {{
    color: var(--ac-mid);
    font-size: 15px;
    font-weight: 600;
    margin: 20px 0 8px;
  }}
  h4 {{
    color: var(--ac-text);
    font-size: 13px;
    font-weight: 600;
    margin: 16px 0 4px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
  }}
  p {{
    margin-bottom: 12px;
    color: var(--ac-text);
  }}
  ul, ol {{
    margin: 8px 0 16px 24px;
  }}
  li {{
    margin-bottom: 6px;
  }}
  /* Table */
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 16px 0;
    font-size: 13px;
  }}
  thead tr {{
    background: var(--ac-purple);
    color: var(--ac-white);
  }}
  thead th {{
    padding: 10px 14px;
    text-align: left;
    font-weight: 600;
    letter-spacing: 0.3px;
  }}
  tbody tr:nth-child(even) {{
    background: var(--ac-light-bg);
  }}
  tbody td {{
    padding: 9px 14px;
    border-bottom: 1px solid var(--ac-gray);
  }}
  /* Code */
  pre {{
    background: #1e1e2e;
    color: #cdd6f4;
    border-left: 4px solid var(--ac-purple);
    padding: 16px 20px;
    border-radius: 4px;
    overflow-x: auto;
    font-family: "Consolas", "Fira Code", monospace;
    font-size: 13px;
    margin: 16px 0;
  }}
  code {{
    background: var(--ac-light-bg);
    color: var(--ac-mid);
    padding: 2px 6px;
    border-radius: 3px;
    font-family: "Consolas", "Fira Code", monospace;
    font-size: 12px;
  }}
  pre code {{
    background: none;
    color: inherit;
    padding: 0;
  }}
  /* Callout box */
  .ac-callout {{
    background: var(--ac-light-bg);
    border-left: 4px solid var(--ac-purple);
    padding: 14px 18px;
    border-radius: 0 4px 4px 0;
    margin: 16px 0;
  }}
  /* Footer */
  .ac-footer {{
    border-top: 3px solid var(--ac-purple);
    padding: 18px 24px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: var(--ac-dark);
    color: rgba(255,255,255,0.6);
    font-size: 11px;
    margin-top: 64px;
  }}
  .ac-footer strong {{ color: var(--ac-white); }}
  /* Print */
  @media print {{
    body {{ background: white; font-size: 12px; }}
    .ac-header {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    thead tr {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    .ac-footer {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  }}
</style>
</head>
<body>
<div class="ac-header">
  <div class="ac-header-bar"></div>
  <div class="ac-header-inner">
    <h1>{title}</h1>
    {subtitle_html}
    <div class="dateline">{date}</div>
  </div>
</div>
<div class="ac-container">
{body}
</div>
<div class="ac-footer">
  <span><strong>Accenture</strong> — Apex Agent</span>
  <span>Generated {date}</span>
</div>
</body>
</html>
"""


def _md_to_html_body(content: str) -> str:
    """Very lightweight markdown → HTML converter for common patterns."""
    lines = content.split("\n")
    html_lines: list[str] = []
    in_ul = False
    in_ol = False
    in_pre = False
    in_table = False

    def close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            html_lines.append("</ul>")
            in_ul = False
        if in_ol:
            html_lines.append("</ol>")
            in_ol = False

    def close_table():
        nonlocal in_table
        if in_table:
            html_lines.append("</tbody></table>")
            in_table = False

    for line in lines:
        # Fenced code block
        if line.strip().startswith("```"):
            if in_pre:
                html_lines.append("</code></pre>")
                in_pre = False
            else:
                close_lists()
                close_table()
                lang = line.strip()[3:].strip()
                html_lines.append(f'<pre><code class="language-{lang}">')
                in_pre = True
            continue
        if in_pre:
            html_lines.append(line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
            continue

        s = line.rstrip()

        # Headings
        m = re.match(r"^(#{1,4})\s+(.+)$", s)
        if m:
            close_lists()
            close_table()
            lvl = len(m.group(1))
            text = _inline_md(m.group(2))
            html_lines.append(f"<h{lvl}>{text}</h{lvl}>")
            continue

        # Horizontal rule
        if re.match(r"^-{3,}$", s) or re.match(r"^\*{3,}$", s):
            close_lists()
            close_table()
            html_lines.append("<hr>")
            continue

        # Table row
        if s.startswith("|") and s.endswith("|"):
            cells = [c.strip() for c in s[1:-1].split("|")]
            if re.match(r"^\|?[\s\-:]+\|", s):
                # Separator row — open tbody
                html_lines.append("<tbody>")
                continue
            if not in_table:
                close_lists()
                html_lines.append('<table><thead><tr>' +
                                  "".join(f"<th>{_inline_md(c)}</th>" for c in cells) +
                                  "</tr></thead>")
                in_table = True
            else:
                html_lines.append("<tr>" +
                                  "".join(f"<td>{_inline_md(c)}</td>" for c in cells) +
                                  "</tr>")
            continue

        close_table()

        # Unordered list
        m2 = re.match(r"^[-*+]\s+(.+)$", s)
        if m2:
            if not in_ul:
                close_lists()
                html_lines.append("<ul>")
                in_ul = True
            html_lines.append(f"<li>{_inline_md(m2.group(1))}</li>")
            continue

        # Ordered list
        m3 = re.match(r"^\d+\.\s+(.+)$", s)
        if m3:
            if not in_ol:
                close_lists()
                html_lines.append("<ol>")
                in_ol = True
            html_lines.append(f"<li>{_inline_md(m3.group(1))}</li>")
            continue

        close_lists()

        # Callout (> blockquote style)
        m4 = re.match(r"^>\s+(.+)$", s)
        if m4:
            html_lines.append(f'<div class="ac-callout">{_inline_md(m4.group(1))}</div>')
            continue

        # Blank line
        if not s:
            html_lines.append("")
            continue

        # Paragraph
        html_lines.append(f"<p>{_inline_md(s)}</p>")

    close_lists()
    close_table()
    if in_pre:
        html_lines.append("</code></pre>")
    return "\n".join(html_lines)


def _inline_md(text: str) -> str:
    """Handle inline markdown: bold, italic, code, links."""
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*(.+?)\*", r"<em>\1</em>", text)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    text = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', text)
    return text


def _html_from_string(title: str, content: str, subtitle: str = "") -> str:
    body = _md_to_html_body(content)
    subtitle_html = f'<div class="subtitle">{subtitle}</div>' if subtitle else ""
    return _HTML_TEMPLATE.format(
        title=title,
        subtitle_html=subtitle_html,
        date=datetime.now().strftime("%B %d, %Y"),
        body=body,
    )


def _html_from_dict(content: dict) -> str:
    """Render a structured dict as themed HTML."""
    title = content.get("title", "Document")
    subtitle = content.get("subtitle", "")
    html_parts: list[str] = []

    for sec in content.get("sections", []):
        lvl = sec.get("level", 2)
        if sec.get("heading"):
            html_parts.append(f'<h{lvl}>{_inline_md(sec["heading"])}</h{lvl}>')
        if sec.get("body"):
            for para in sec["body"].split("\n\n"):
                html_parts.append(f"<p>{_inline_md(para.strip())}</p>")
        bullets = sec.get("bullets", [])
        if bullets:
            html_parts.append("<ul>")
            for b in bullets:
                html_parts.append(f"<li>{_inline_md(b)}</li>")
            html_parts.append("</ul>")
        tbl = sec.get("table")
        if tbl and tbl.get("headers") and tbl.get("rows"):
            html_parts.append('<table><thead><tr>')
            html_parts.append("".join(f"<th>{h}</th>" for h in tbl["headers"]))
            html_parts.append("</tr></thead><tbody>")
            for row in tbl["rows"]:
                html_parts.append("<tr>" +
                                  "".join(f"<td>{c}</td>" for c in row) +
                                  "</tr>")
            html_parts.append("</tbody></table>")

    subtitle_html = f'<div class="subtitle">{subtitle}</div>' if subtitle else ""
    return _HTML_TEMPLATE.format(
        title=title,
        subtitle_html=subtitle_html,
        date=datetime.now().strftime("%B %d, %Y"),
        body="\n".join(html_parts),
    )


# ── Master generate_document ──────────────────────────────────────────────────

def generate_document(session_id: str, filename: str,
                      format: str, content: Any,
                      folder: str = "generated") -> dict:
    """Generate a formatted document and save it under the given folder.

    Supported formats: md, txt, csv, html, docx, pptx, xlsx.
    folder: subfolder within the session work-area (created if missing).
            Defaults to 'generated'; use e.g. 'reports' or 'data/raw' to organize.

    content can be:
    - A plain string (markdown for docx/pptx/html; CSV rows for xlsx).
    - A structured dict for richer output:
        docx: {title, subtitle?, sections:[{heading, level?, body?, bullets?[], table?:{headers,rows}}]}
        pptx: {title, subtitle?, slides:[{title, content?, bullets?[]}]}
        xlsx: {sheets:[{name, headers[], rows[[]]}]}
        html: {title, subtitle?, sections:[{heading, level?, body?, bullets?[], table?:{headers,rows}}]}
    """
    try:
        folder = (folder or "generated").strip("/") or "generated"
        gen_dir = _safe_path(session_id, folder, create=True)
        gen_dir.mkdir(parents=True, exist_ok=True)

        fmt = format.lower().lstrip(".")
        if fmt in ("markdown",):            fmt = "md"
        if fmt in ("text",):                fmt = "txt"
        if fmt in ("word",):                fmt = "docx"
        if fmt in ("powerpoint", "ppt"):    fmt = "pptx"
        if fmt in ("excel", "xls"):         fmt = "xlsx"

        if fmt in ("md", "txt", "csv"):
            name = _safe_name(filename, fmt)
            out = gen_dir / name
            text = content if isinstance(content, str) else str(content)
            out.write_text(text, encoding="utf-8")

        elif fmt == "html":
            name = _safe_name(filename, "html")
            out = gen_dir / name
            if isinstance(content, dict):
                html = _html_from_dict(content)
            else:
                title = filename.replace("_", " ").replace("-", " ").title()
                html = _html_from_string(title, content if isinstance(content, str) else str(content))
            out.write_text(html, encoding="utf-8")

        elif fmt == "docx":
            name = _safe_name(filename, "docx")
            out = gen_dir / name
            if isinstance(content, dict):
                doc = _docx_from_dict(content)
            else:
                doc = _docx_from_string(content if isinstance(content, str) else str(content))
            doc.save(out)

        elif fmt == "pptx":
            name = _safe_name(filename, "pptx")
            out = gen_dir / name
            if isinstance(content, dict):
                prs = _pptx_from_dict(content)
            else:
                prs = _pptx_from_string(content if isinstance(content, str) else str(content))
            prs.save(out)

        elif fmt == "xlsx":
            name = _safe_name(filename, "xlsx")
            out = gen_dir / name
            if isinstance(content, dict):
                wb = _xlsx_from_dict(content)
            else:
                wb = _xlsx_from_string(content if isinstance(content, str) else str(content))
            wb.save(out)

        else:
            return {
                "error": (f"Unsupported format: {format!r}. "
                          "Use: md, txt, csv, html, docx, pptx, xlsx"),
            }

        rel = f"{folder}/{name}"
        return {
            "ok": True,
            "filename": name,
            "path": rel,
            "format": fmt,
            "size": out.stat().st_size,
            "download_url": _dl_url(session_id, rel),
        }

    except ValueError as exc:
        return {"error": str(exc)}
    except ImportError as exc:
        return {"error": f"Missing library for {format}: {exc}"}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"Document generation failed: {exc}"}


# ── Lifecycle ─────────────────────────────────────────────────────────────────

def purge_session_files(session_id: str) -> dict:
    """Remove a session's entire work-area folder (called when the chat session is
    deleted, so files never outlive their conversation). No-op if it never existed."""
    try:
        root = _session_root(session_id, create=False)
        if root.exists():
            shutil.rmtree(root)
            return {"ok": True, "purged": str(session_id)}
        return {"ok": True, "purged": str(session_id), "note": "no files on disk"}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Purge failed: {exc}"}


def list_orphan_sessions(live_session_ids: set) -> list[str]:
    """Return session-folder names under WORK_AREA_ROOT that are NOT in the live set
    (their chat session was deleted). Used by the server's cleanup sweeper."""
    if not WORK_AREA_ROOT.exists():
        return []
    orphans: list[str] = []
    live = {str(s) for s in live_session_ids}
    for item in WORK_AREA_ROOT.iterdir():
        if item.is_dir() and item.name not in live:
            orphans.append(item.name)
    return orphans


# ── Uploads (user-provided files, not agent-generated) ────────────────────────

def _clean_filename(name: str) -> str:
    """Sanitize an uploaded filename to a single, URL-safe, ASCII segment.
    Strips path separators and leading dots so it can never be '.', '..', or escape."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", (name or "").strip())
    name = re.sub(r"_+", "_", name).strip("_").lstrip(".") or "file"
    return name[:200] or "file"


def save_uploaded_file(session_id: str, folder: str, filename: str,
                       raw_bytes: bytes) -> dict:
    """Save an arbitrary user-uploaded file into <session>/<folder>/ (any type).
    Auto-suffixes on name collision. folder='' saves to the session root."""
    try:
        folder = (folder or "").strip("/")
        if folder:
            dirp = _safe_path(session_id, folder, create=True)
        else:
            dirp = _session_root(session_id, create=True)
        dirp.mkdir(parents=True, exist_ok=True)
        target = dirp / _clean_filename(filename)
        if target.exists():
            target = _dedupe(target)
        target.write_bytes(raw_bytes)
        rel = str(target.relative_to(_session_root(session_id, create=True)))
        return {"ok": True, "path": rel, "name": target.name,
                "size": len(raw_bytes), "download_url": _dl_url(session_id, rel)}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Upload failed: {exc}"}


def save_input_file(session_id: str, filename: str, data: bytes) -> dict:
    """Mirror a chat attachment into <session>/input/. Idempotent: if a same-named
    file with the same size already exists, it's left as-is (so retries don't
    duplicate). Called by the worker when it processes an uploaded attachment."""
    try:
        if not data:
            return {"error": "empty"}
        input_dir = _safe_path(session_id, "input", create=True)
        input_dir.mkdir(parents=True, exist_ok=True)
        target = input_dir / _clean_filename(filename)
        if target.exists() and target.stat().st_size == len(data):
            return {"ok": True, "path": "input/" + target.name, "note": "already present"}
        if target.exists():
            target = _dedupe(target)
        target.write_bytes(data)
        rel = str(target.relative_to(_session_root(session_id, create=True)))
        return {"ok": True, "path": rel}
    except ValueError as exc:
        return {"error": str(exc)}
    except OSError as exc:
        return {"error": f"Input mirror failed: {exc}"}


# ── Serving ───────────────────────────────────────────────────────────────────

def get_file_for_serve(session_id: str, rel_path: str) -> Path | None:
    """Return an absolute Path if the file exists and is within the session root."""
    try:
        target = _safe_path(session_id, rel_path)
        return target if (target.exists() and target.is_file()) else None
    except ValueError:
        return None
