"""Offline Markdown-to-HTML and Mermaid flowchart SVG renderer for GUI preview."""

from __future__ import annotations

import html
import json
import re
from collections import defaultdict, deque
from pathlib import Path

_EDGE_RE = re.compile(
    r'^\s*(?P<src_id>[A-Za-z0-9_]+)(?:\["(?P<src_lbl>[^"]*)"\])?\s*-->\s*'
    r'(?P<dst_id>[A-Za-z0-9_]+)(?:\["(?P<dst_lbl>[^"]*)"\])?\s*$'
)
_NODE_RE = re.compile(r'^\s*(?P<nid>[A-Za-z0-9_]+)\["(?P<lbl>[^"]*)"\]\s*$')
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_LINE_BADGE_RE = re.compile(r"\*\((L\d+)\)\*")


def _unescape_mermaid(text: str) -> str:
    return text.replace("#quot;", '"').strip()


def render_mermaid_svg(mermaid_source: str) -> str:
    """Render a Mermaid flowchart LR/TD block into a self-contained offline SVG."""
    lines = [ln.strip() for ln in mermaid_source.splitlines() if ln.strip()]
    direction = "LR"
    nodes: dict[str, str] = {}
    edges: list[tuple[str, str]] = []

    for ln in lines:
        if ln.lower().startswith("flowchart "):
            parts = ln.split()
            if len(parts) >= 2 and parts[1].upper() in ("LR", "TD", "TB"):
                direction = parts[1].upper()
            continue
        m_edge = _EDGE_RE.match(ln)
        if m_edge:
            s_id = m_edge.group("src_id")
            d_id = m_edge.group("dst_id")
            s_lbl = _unescape_mermaid(m_edge.group("src_lbl") or s_id)
            d_lbl = _unescape_mermaid(m_edge.group("dst_lbl") or d_id)
            nodes.setdefault(s_id, s_lbl)
            nodes.setdefault(d_id, d_lbl)
            edges.append((s_id, d_id))
            continue
        m_node = _NODE_RE.match(ln)
        if m_node:
            n_id = m_node.group("nid")
            nodes.setdefault(n_id, _unescape_mermaid(m_node.group("lbl") or n_id))

    if not nodes:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="420" height="80" class="mermaid-svg">'
            '<rect x="10" y="10" width="400" height="60" rx="8" fill="#f8fafc" stroke="#cbd5e1"/>'
            '<text x="210" y="45" text-anchor="middle" fill="#64748b" font-size="13">'
            "No dependency edges detected"
            "</text></svg>"
        )

    # Assign topological ranks (longest path from roots, cycle-safe)
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {nid: 0 for nid in nodes}
    for src, dst in edges:
        if dst not in adj[src]:
            adj[src].append(dst)
            indeg[dst] += 1

    rank: dict[str, int] = {nid: 0 for nid in nodes}
    q = deque([nid for nid, deg in indeg.items() if deg == 0])
    visited_count = 0
    while q and visited_count < len(nodes) * 4:
        cur = q.popleft()
        visited_count += 1
        for nxt in adj[cur]:
            if rank[nxt] < rank[cur] + 1 and rank[cur] + 1 <= len(nodes):
                rank[nxt] = rank[cur] + 1
            indeg[nxt] -= 1
            if indeg[nxt] <= 0:
                q.append(nxt)

    layers: dict[int, list[str]] = defaultdict(list)
    for nid in nodes:
        layers[rank[nid]].append(nid)

    # Compute node box sizes
    node_w: dict[str, int] = {}
    for nid, lbl in nodes.items():
        node_w[nid] = max(120, min(280, len(lbl) * 8 + 28))
    node_h = 40
    gap_x = 64
    gap_y = 24
    pad = 24

    coords: dict[str, tuple[int, int]] = {}
    if direction == "LR":
        cur_x = pad
        max_h = 0
        for r in sorted(layers.keys()):
            col_nodes = layers[r]
            col_w = max(node_w[n] for n in col_nodes)
            cur_y = pad
            for nid in col_nodes:
                coords[nid] = (cur_x, cur_y)
                cur_y += node_h + gap_y
            max_h = max(max_h, cur_y - gap_y + pad)
            cur_x += col_w + gap_x
        svg_w = max(360, cur_x - gap_x + pad)
        svg_h = max(140, max_h)
    else:
        cur_y = pad
        max_w = 0
        for r in sorted(layers.keys()):
            row_nodes = layers[r]
            cur_x = pad
            for nid in row_nodes:
                coords[nid] = (cur_x, cur_y)
                cur_x += node_w[nid] + gap_y
            max_w = max(max_w, cur_x - gap_y + pad)
            cur_y += node_h + gap_x
        svg_w = max(360, max_w)
        svg_h = max(140, cur_y - gap_x + pad)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w} {svg_h}" '
        f'width="{svg_w}" height="{svg_h}" class="mermaid-svg">',
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/>',
        "</marker>",
        "</defs>",
    ]

    for src, dst in edges:
        sx, sy = coords[src]
        dx, dy = coords[dst]
        sw, dw = node_w[src], node_w[dst]
        if direction == "LR":
            x1, y1 = sx + sw, sy + node_h // 2
            x2, y2 = dx, dy + node_h // 2
            cx = (x1 + x2) // 2
            d = f"M {x1} {y1} C {cx} {y1}, {cx} {y2}, {x2} {y2}"
        else:
            x1, y1 = sx + sw // 2, sy + node_h
            x2, y2 = dx + dw // 2, dy
            cy = (y1 + y2) // 2
            d = f"M {x1} {y1} C {x1} {cy}, {x2} {cy}, {x2} {y2}"
        parts.append(
            f'<path d="{d}" fill="none" stroke="#64748b" stroke-width="1.8" marker-end="url(#arrow)"/>'
        )

    for nid, lbl in nodes.items():
        x, y = coords[nid]
        w = node_w[nid]
        short_lbl = lbl if len(lbl) <= 32 else lbl[:29] + "..."
        safe_lbl = html.escape(short_lbl)
        safe_full = html.escape(lbl)
        parts.append(
            f'<g class="node"><title>{safe_full}</title>'
            f'<rect x="{x}" y="{y}" width="{w}" height="{node_h}" rx="8" '
            f'fill="#eff6ff" stroke="#3b82f6" stroke-width="1.5"/>'
            f'<text x="{x + w // 2}" y="{y + 25}" text-anchor="middle" '
            f'fill="#1e293b" font-family="Segoe UI, Consolas, monospace" font-size="12" font-weight="600">'
            f"{safe_lbl}</text></g>"
        )

    parts.append("</svg>")
    return "\n".join(parts)


def _format_inline(text: str) -> str:
    escaped = html.escape(text)
    escaped = _LINE_BADGE_RE.sub(r'<span class="line-badge">\1</span>', escaped)
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    escaped = _INLINE_CODE_RE.sub(r"<code>\1</code>", escaped)
    for kw in ("Raises:", "Hatalar:"):
        escaped = escaped.replace(kw, f'<span class="raises-pill">{kw[:-1]}</span>')
    return escaped


def _parse_table(lines: list[str], start_idx: int) -> tuple[str, int]:
    rows: list[list[str]] = []
    idx = start_idx
    while idx < len(lines) and lines[idx].strip().startswith("|"):
        cells = [c.strip() for c in lines[idx].strip().strip("|").split("|")]
        rows.append(cells)
        idx += 1

    if len(rows) < 2:
        return f"<p>{_format_inline(lines[start_idx])}</p>", start_idx + 1

    headers = rows[0]
    align_row = rows[1]
    alignments = ["right" if a.endswith(":") and not a.startswith(":") else "left" for a in align_row]

    out = ['<div class="table-wrap"><table><thead><tr>']
    for col_i, h in enumerate(headers):
        al = alignments[col_i] if col_i < len(alignments) else "left"
        out.append(f'<th style="text-align:{al}">{_format_inline(h)}</th>')
    out.append("</tr></thead><tbody>")

    for row in rows[2:]:
        out.append("<tr>")
        for col_i, cell in enumerate(row):
            al = alignments[col_i] if col_i < len(alignments) else "left"
            out.append(f'<td style="text-align:{al}">{_format_inline(cell)}</td>')
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "\n".join(out), idx


def render_markdown_to_html(markdown_text: str, title: str = "Autodoc Preview") -> str:
    """Convert generated autodoc Markdown into a standalone, zero-cost HTML preview."""
    lines = markdown_text.splitlines()
    body_parts: list[str] = []
    in_file_card = False
    in_list = False
    i = 0

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            body_parts.append("</ul>")
            in_list = False

    def close_card() -> None:
        nonlocal in_file_card
        close_list()
        if in_file_card:
            body_parts.append("</div>")
            in_file_card = False

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            close_list()
            i += 1
            continue

        # Fenced code / Mermaid block
        if stripped.startswith("```"):
            close_list()
            lang = stripped[3:].strip().lower()
            i += 1
            block: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1  # consume closing ```
            code_str = "\n".join(block)
            if lang == "mermaid":
                svg = render_mermaid_svg(code_str)
                body_parts.append(
                    '<div class="diagram-card">'
                    '<div class="diagram-toolbar">'
                    '<span>Mermaid Architecture Diagram (Offline SVG)</span>'
                    '<button class="btn-sm" onclick="downloadDiagramPng()">PNG Indir</button>'
                    "</div>"
                    f'<div class="diagram-canvas" id="mermaid-canvas">{svg}</div>'
                    "</div>"
                )
            else:
                body_parts.append(f"<pre><code>{html.escape(code_str)}</code></pre>")
            continue

        # Headings
        if stripped.startswith("# "):
            close_card()
            body_parts.append(f"<h1>{_format_inline(stripped[2:])}</h1>")
            i += 1
            continue
        if stripped.startswith("## "):
            close_card()
            body_parts.append(f"<h2>{_format_inline(stripped[3:])}</h2>")
            i += 1
            continue
        if stripped.startswith("### "):
            close_card()
            body_parts.append(f'<div class="file-card"><h3>{_format_inline(stripped[4:])}</h3>')
            in_file_card = True
            i += 1
            continue

        # Table
        if stripped.startswith("|") and i + 1 < len(lines) and lines[i + 1].strip().startswith("|"):
            close_list()
            tbl_html, i = _parse_table(lines, i)
            body_parts.append(tbl_html)
            continue

        # Blockquote
        if stripped.startswith("> "):
            close_list()
            body_parts.append(f"<blockquote>{_format_inline(stripped[2:])}</blockquote>")
            i += 1
            continue

        # Bullet list
        if stripped.startswith("- ") or stripped.startswith("* "):
            if not in_list:
                body_parts.append('<ul class="symbol-list">')
                in_list = True
            is_sub = raw.startswith("  ")
            cls = ' class="sub-item"' if is_sub else ""
            body_parts.append(f"<li{cls}>{_format_inline(stripped[2:])}</li>")
            i += 1
            continue

        close_list()
        body_parts.append(f"<p>{_format_inline(stripped)}</p>")
        i += 1

    close_card()

    safe_title = html.escape(title)
    # Escape '</' inside JSON to prevent premature </script> termination
    raw_md_json = json.dumps(markdown_text).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title>
<style>
  :root {{
    --bg: #f8fafc; --surface: #ffffff; --text: #0f172a; --muted: #475569;
    --border: #e2e8f0; --accent: #2563eb; --code-bg: #f1f5f9;
    --badge-bg: #dbeafe; --badge-fg: #1d4ed8; --raises-bg: #fee2e2; --raises-fg: #b91c1c;
  }}
  body.dark {{
    --bg: #0f172a; --surface: #1e293b; --text: #f1f5f9; --muted: #94a3b8;
    --border: #334155; --accent: #60a5fa; --code-bg: #0f172a;
    --badge-bg: #1e3a8a; --badge-fg: #93c5fd; --raises-bg: #7f1d1d; --raises-fg: #fecaca;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.6;
  }}
  .topbar {{
    position: sticky; top: 0; z-index: 10; background: var(--surface);
    border-bottom: 1px solid var(--border); padding: 10px 24px;
    display: flex; justify-content: space-between; align-items: center; gap: 12px;
  }}
  .topbar-title {{ font-weight: 700; font-size: 14px; color: var(--muted); }}
  .topbar-actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .btn, .btn-sm {{
    border: 1px solid var(--border); background: var(--surface); color: var(--text);
    padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 500;
  }}
  .btn:hover, .btn-sm:hover {{ border-color: var(--accent); color: var(--accent); }}
  .btn-sm {{ padding: 4px 10px; font-size: 12px; }}
  .container {{ max-width: 980px; margin: 24px auto; padding: 0 20px 48px; }}
  h1 {{ font-size: 28px; margin-bottom: 8px; }}
  h2 {{ font-size: 20px; margin-top: 28px; border-bottom: 1px solid var(--border); padding-bottom: 6px; }}
  blockquote {{
    margin: 10px 0; padding: 8px 14px; border-left: 4px solid var(--accent);
    background: var(--code-bg); border-radius: 0 6px 6px 0; color: var(--muted);
  }}
  code {{
    font-family: Consolas, "Cascadia Code", monospace; font-size: 0.9em;
    background: var(--code-bg); padding: 2px 6px; border-radius: 4px;
  }}
  pre {{ background: var(--code-bg); padding: 14px; border-radius: 8px; overflow-x: auto; }}
  .table-wrap {{ overflow-x: auto; margin: 12px 0; }}
  table {{ width: 100%; border-collapse: collapse; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; }}
  th, td {{ padding: 10px 14px; border-bottom: 1px solid var(--border); font-size: 14px; }}
  th {{ background: var(--code-bg); font-weight: 600; }}
  .diagram-card {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 14px; margin: 14px 0;
  }}
  .diagram-toolbar {{
    display: flex; justify-content: space-between; align-items: center;
    font-size: 12px; color: var(--muted); margin-bottom: 10px;
  }}
  .diagram-canvas {{ overflow-x: auto; text-align: center; }}
  .mermaid-svg {{ max-width: 100%; height: auto; }}
  .file-card {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 16px 20px; margin: 14px 0; box-shadow: 0 1px 2px rgba(0,0,0,0.03);
  }}
  .file-card h3 {{ margin: 0 0 10px; font-size: 16px; color: var(--accent); }}
  .symbol-list {{ list-style: none; padding-left: 0; margin: 8px 0 0; }}
  .symbol-list li {{ padding: 6px 0; border-top: 1px dashed var(--border); }}
  .symbol-list li:first-child {{ border-top: none; }}
  .symbol-list li.sub-item {{ padding-left: 20px; border-top: none; color: var(--muted); font-size: 14px; }}
  .line-badge {{
    display: inline-block; background: var(--badge-bg); color: var(--badge-fg);
    font-family: Consolas, monospace; font-size: 11px; font-weight: 700;
    padding: 1px 6px; border-radius: 999px; margin-left: 6px;
  }}
  .raises-pill {{
    display: inline-block; background: var(--raises-bg); color: var(--raises-fg);
    font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 4px; margin-right: 4px;
  }}
</style>
</head>
<body>
  <div class="topbar">
    <div class="topbar-title">autodoc — Rendered Documentation Preview</div>
    <div class="topbar-actions">
      <button class="btn" id="copyBtn" onclick="copyMarkdown()">Markdown Kopyala</button>
      <button class="btn" onclick="downloadMarkdown()">.md Indir</button>
      <button class="btn" onclick="document.body.classList.toggle('dark')">Tema</button>
    </div>
  </div>
  <main class="container">
    {"".join(body_parts)}
  </main>
  <script>
    const RAW_MARKDOWN = {raw_md_json};
    function copyMarkdown() {{
      navigator.clipboard.writeText(RAW_MARKDOWN).then(() => {{
        const btn = document.getElementById("copyBtn");
        const orig = btn.textContent;
        btn.textContent = "Kopyalandi!";
        setTimeout(() => btn.textContent = orig, 1500);
      }});
    }}
    function downloadMarkdown() {{
      const blob = new Blob([RAW_MARKDOWN], {{ type: "text/markdown;charset=utf-8" }});
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "README.md";
      a.click();
      URL.revokeObjectURL(a.href);
    }}
    function downloadDiagramPng() {{
      const svg = document.querySelector("#mermaid-canvas svg");
      if (!svg) return;
      const xml = new XMLSerializer().serializeToString(svg);
      const img = new Image();
      img.onload = () => {{
        const canvas = document.createElement("canvas");
        canvas.width = img.width * 2;
        canvas.height = img.height * 2;
        const ctx = canvas.getContext("2d");
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.scale(2, 2);
        ctx.drawImage(img, 0, 0);
        const a = document.createElement("a");
        a.href = canvas.toDataURL("image/png");
        a.download = "architecture_diagram.png";
        a.click();
      }};
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);
    }}
  </script>
</body>
</html>
"""


def write_html_preview(markdown_text: str, out_path: str | Path, title: str = "Autodoc Preview") -> Path:
    """Render Markdown to an offline HTML file and return its Path."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_markdown_to_html(markdown_text, title=title), encoding="utf-8")
    return target
