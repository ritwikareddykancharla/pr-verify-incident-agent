"""Generate hand-drawn Excalidraw (.excalidraw + .svg) diagrams
for PR Verify & Incident Diagnostics Agent, copied into docs/ and web/.
"""

from __future__ import annotations

import json
import random
import shutil
import uuid
from pathlib import Path
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = REPO_ROOT / "docs"
WEB_DIR = REPO_ROOT / "web"
DOCS_DIR.mkdir(parents=True, exist_ok=True)
WEB_DIR.mkdir(parents=True, exist_ok=True)

FONT = "'Virgil', 'Segoe Print', 'Comic Sans MS', sans-serif"


def _jitter_rect_path(x: float, y: float, w: float, h: float, r: float, rng: random.Random) -> str:
    def j(v: float, amp: float = 1.35) -> float:
        return round(v + rng.uniform(-amp, amp), 1)

    pts = [
        f"M {j(x + r)} {j(y)}",
        f"Q {j(x + w / 2)} {j(y)} {j(x + w - r)} {j(y)}",
        f"Q {j(x + w)} {j(y)} {j(x + w)} {j(y + r)}",
        f"Q {j(x + w)} {j(y + h / 2)} {j(x + w)} {j(y + h - r)}",
        f"Q {j(x + w)} {j(y + h)} {j(x + w - r)} {j(y + h)}",
        f"Q {j(x + w / 2)} {j(y + h)} {j(x + r)} {j(y + h)}",
        f"Q {j(x)} {j(y + h)} {j(x)} {j(y + h - r)}",
        f"Q {j(x)} {j(y + h / 2)} {j(x)} {j(y + r)}",
        f"Q {j(x)} {j(y)} {j(x + r)} {j(y)}",
    ]
    return " ".join(pts)


def _svg_header(width: int, height: int, title: str, subtitle: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        "  <defs>",
        '    <marker id="ex-arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse">',
        '      <path d="M 1 1.5 L 8.8 5 L 1 8.5" fill="none" stroke="#1e293b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
        "    </marker>",
        '    <pattern id="ex-grid" width="24" height="24" patternUnits="userSpaceOnUse">',
        '      <path d="M 24 0 L 0 0 0 24" fill="none" stroke="#cbd5e1" stroke-width="0.65" opacity="0.55"/>',
        "    </pattern>",
        "  </defs>",
        f'  <rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="#F8FAFC"/>',
        f'  <rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="url(#ex-grid)"/>',
        f'  <text x="32" y="38" font-family="{FONT}" font-size="22" font-weight="700" fill="#0f172a">{escape(title)}</text>',
        f'  <text x="32" y="61" font-family="{FONT}" font-size="13.5" fill="#475569">{escape(subtitle)}</text>',
    ]


def _svg_arrow(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    label: str,
    rng: random.Random,
    color: str = "#0f172a",
    dashed: bool = False,
    label_dy: float = -12.0,
) -> list[str]:
    mx = (x1 + x2) / 2.0 + rng.uniform(-2.0, 2.0)
    my = (y1 + y2) / 2.0 + rng.uniform(-2.0, 2.0)
    dash_attr = ' stroke-dasharray="7 5"' if dashed else ""
    lines = [
        f'  <path d="M {x1:.1f} {y1:.1f} Q {mx:.1f} {my:.1f} {x2:.1f} {y2:.1f}" fill="none" stroke="{color}" stroke-width="2.1" stroke-linecap="round"{dash_attr} marker-end="url(#ex-arr)"/>'
    ]
    if label:
        bw = max(56.0, len(label) * 7.1 + 16.0)
        lx = mx - bw / 2.0
        ly = my + label_dy - 10.0
        lines.append(
            f'  <rect x="{lx:.1f}" y="{ly:.1f}" width="{bw:.1f}" height="20" rx="4" fill="#F8FAFC" stroke="{color}" stroke-width="1.1"/>'
            f'<text x="{mx:.1f}" y="{ly + 14.0:.1f}" text-anchor="middle" font-family="{FONT}" font-size="11.5" font-weight="700" fill="{color}">{escape(label)}</text>'
        )
    return lines


def _render_boxes_and_excalidraw(boxes: list[dict], arrows: list[tuple], width: int, height: int, title: str, subtitle: str, seed: int) -> tuple[dict, str]:
    rng = random.Random(seed)
    svg = _svg_header(width, height, title, subtitle)
    elements = []

    for b in boxes:
        path = _jitter_rect_path(b["x"], b["y"], b["w"], b["h"], 10, rng)
        svg.append(f'  <path d="{path}" fill="{b["fill"]}" stroke="{b["stroke"]}" stroke-width="2.2" stroke-linejoin="round"/>')
        svg.append(f'  <text x="{b["x"] + 14}" y="{b["y"] + 28}" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#0f172a">{escape(b["title"])}</text>')
        for i, line in enumerate(b["bullets"]):
            svg.append(f'  <text x="{b["x"] + 14}" y="{b["y"] + 54 + i * 21}" font-family="{FONT}" font-size="12.2" fill="#1e293b">{escape(line)}</text>')

        elements.append({
            "id": b["id"],
            "type": "rectangle",
            "x": b["x"],
            "y": b["y"],
            "width": b["w"],
            "height": b["h"],
            "strokeColor": b["stroke"],
            "backgroundColor": b["fill"],
            "fillStyle": "solid",
            "strokeWidth": 2,
            "roughness": 1,
            "roundness": {"type": 3},
            "seed": rng.randint(1, 999999),
        })
        elements.append({
            "id": f"{b['id']}_txt",
            "type": "text",
            "x": b["x"] + 14,
            "y": b["y"] + 12,
            "width": b["w"] - 28,
            "height": b["h"] - 20,
            "text": b["title"] + "\n" + "\n".join(b["bullets"]),
            "fontSize": 13,
            "fontFamily": 1,
            "strokeColor": "#0f172a",
            "seed": rng.randint(1, 999999),
        })

    for a in arrows:
        x1, y1, x2, y2, label, color, dashed, dy = a
        svg.extend(_svg_arrow(x1, y1, x2, y2, label, rng, color=color, dashed=dashed, label_dy=dy))
        elements.append({
            "id": str(uuid.uuid4())[:8],
            "type": "arrow",
            "x": x1,
            "y": y1,
            "width": abs(x2 - x1),
            "height": abs(y2 - y1),
            "points": [[0, 0], [x2 - x1, y2 - y1]],
            "strokeColor": color,
            "strokeWidth": 2,
            "roughness": 1,
            "seed": rng.randint(1, 999999),
        })

    svg.append("</svg>")
    excalidraw = {
        "type": "excalidraw",
        "version": 2,
        "source": "pr-verify-incident-agent",
        "elements": elements,
        "appState": {"viewBackgroundColor": "#F8FAFC", "gridSize": 24},
        "files": {},
    }
    return excalidraw, "\n".join(svg)


def build_architecture_diagram() -> tuple[dict, str]:
    boxes = [
        {
            "id": "w1_in", "x": 28, "y": 98, "w": 276, "h": 146,
            "fill": "#ECFEFF", "stroke": "#0891B2",
            "title": "1. PR Trigger & FastMCP Read",
            "bullets": [
                "• GitHub Actions PR / API webhook",
                "• get_pr_diff(pr_id)",
                "• read_changed_file(pr_id, path)",
                "• list_repo_tests(pr_id)",
            ],
        },
        {
            "id": "w1_llm", "x": 366, "y": 98, "w": 280, "h": 146,
            "fill": "#F0F9FF", "stroke": "#0284C7",
            "title": "2. Claude Haiku 4.5 Synthesizer",
            "bullets": [
                "• Flags breaking API/logic risks",
                "• Structured Pydantic PRRiskFinding",
                "• Drafts targeted pytest candidates",
                "• Rate-limited AWS Bedrock layer",
            ],
        },
        {
            "id": "w1_gate", "x": 708, "y": 98, "w": 284, "h": 146,
            "fill": "#DCFCE7", "stroke": "#15803D",
            "title": "3. Real Pytest Execution Gate",
            "bullets": [
                "• AST safety + isolated temp dir",
                "• Subprocess `pytest -q` execution",
                "• Silent filter discards broken drafts",
                "• Posts ONLY verified tests to PR",
            ],
        },
        {
            "id": "w2_in", "x": 28, "y": 292, "w": 276, "h": 146,
            "fill": "#FEF3C7", "stroke": "#B45309",
            "title": "4. Incident Alert & Hop Cap",
            "bullets": [
                "• SEV1/SEV2 alert intake API/CLI",
                "• FastMCP ci-incident-ops-mcp",
                "• Strict max_hops = 6 enforcement",
                "• OpenTelemetry span tracing",
            ],
        },
        {
            "id": "w2_mcp", "x": 366, "y": 292, "w": 280, "h": 146,
            "fill": "#E0F2FE", "stroke": "#0369A1",
            "title": "5. Read-Only Deploy & Log Tools",
            "bullets": [
                "• list_recent_commits & commit_diff",
                "• query_structured_logs(svc, 15m)",
                "• get_error_rate_series(service)",
                "• get_service_dependencies(service)",
            ],
        },
        {
            "id": "w2_out", "x": 708, "y": 292, "w": 284, "h": 146,
            "fill": "#FEE2E2", "stroke": "#DC2626",
            "title": "6. Human-Gated Diagnostic Brief",
            "bullets": [
                "• Exact culprit commit SHA + log IDs",
                "• Dry-run rollback command only",
                "• requires_human_approval = True",
                "• Prod writes raise ReadOnlyError",
            ],
        },
        {
            "id": "infra", "x": 1052, "y": 98, "w": 264, "h": 340,
            "fill": "#F1F5F9", "stroke": "#334155",
            "title": "7. Serverless AWS Edge",
            "bullets": [
                "• CloudFront CDN + OAC (TLS)",
                "• Private S3 static workbench",
                "• /api/* -> Lambda Python 3.12",
                "• Attached Bedrock rate-limiter",
                "• Layer v2 + DynamoDB table",
                "• $0 idle cost architecture",
                "• Real subprocess pytest in /tmp",
                "• OTel spans + JSON audit trail",
            ],
        },
    ]
    arrows = [
        (304, 171, 366, 171, "diff + src", "#0891B2", False, -14),
        (646, 171, 708, 171, "drafts", "#0284C7", False, -14),
        (992, 171, 1052, 171, "verified PR", "#15803D", False, -14),
        (304, 365, 366, 365, "<= 6 hops", "#B45309", False, -14),
        (646, 365, 708, 365, "correlate", "#0369A1", False, -14),
        (992, 365, 1052, 365, "dry-run brief", "#DC2626", False, -14),
        (506, 292, 506, 244, "Bedrock Haiku 4.5", "#334155", True, 0),
    ]
    return _render_boxes_and_excalidraw(
        boxes=boxes,
        arrows=arrows,
        width=1344,
        height=470,
        title="PR Verify & Incident Diagnostics Agent — System Blueprint",
        subtitle="Excalidraw Architecture · Execution-Gated Pytest Bot, Hop-Capped Read-Only FastMCP & Claude Haiku 4.5 on AWS Serverless",
        seed=42,
    )


def build_sequence_diagram() -> tuple[dict, str]:
    rng = random.Random(99)
    width, height = 1320, 560
    title = "Execution Gate & Hop-Capped Incident Diagnostics — Sequence Flow"
    subtitle = "Workflow 1 (PR Silent Filter Invariant) + Workflow 2 (Read-Only FastMCP Correlation, Zero Autonomous Mutations)"
    svg = _svg_header(width, height, title, subtitle)
    elements = []

    lanes = [
        ("CI / On-Call", 110, "#ECFEFF", "#0891B2"),
        ("FastMCP Server", 360, "#E0F2FE", "#0369A1"),
        ("Claude Haiku 4.5", 620, "#F0F9FF", "#0284C7"),
        ("Pytest Sandbox", 890, "#DCFCE7", "#15803D"),
        ("Operator / PR", 1165, "#FEF3C7", "#B45309"),
    ]
    for idx, (name, cx, fill, stroke) in enumerate(lanes):
        bx = cx - 92
        path = _jitter_rect_path(bx, 90, 184, 42, 8, rng)
        svg.append(f'  <path d="{path}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        svg.append(f'  <text x="{cx}" y="116" text-anchor="middle" font-family="{FONT}" font-size="13.5" font-weight="700" fill="#0f172a">{escape(name)}</text>')
        svg.append(f'  <line x1="{cx}" y1="134" x2="{cx}" y2="528" stroke="#94a3b8" stroke-width="1.6" stroke-dasharray="6 5"/>')
        elements.append({
            "id": f"lane_{idx}",
            "type": "rectangle",
            "x": bx,
            "y": 90,
            "width": 184,
            "height": 42,
            "strokeColor": stroke,
            "backgroundColor": fill,
            "fillStyle": "solid",
            "strokeWidth": 2,
            "roughness": 1,
            "seed": rng.randint(1, 999999),
        })

    # Divider banner for Workflow 1 vs Workflow 2
    svg.append('  <rect x="28" y="148" width="1264" height="24" rx="4" fill="#E0F2FE" stroke="#0891B2" stroke-width="1.2"/>')
    svg.append(f'  <text x="42" y="164" font-family="{FONT}" font-size="12" font-weight="700" fill="#0369A1">WORKFLOW 1 — EXECUTION-VERIFIED PR TEST BOT (SILENT FILTER INVARIANT)</text>')

    steps = [
        (110, 360, 198, "1. get_pr_diff + read_changed_file + list_repo_tests (READ_ONLY)", "#0891B2", False),
        (360, 620, 236, "2. Prompt diff + full module -> risk findings + candidate pytests", "#0284C7", False),
        (620, 890, 274, "3. AST safety check + isolated subprocess `pytest -q` run", "#15803D", False),
        (890, 1165, 312, "4. Discard broken drafts silently; post ONLY verified tests", "#B45309", False),
    ]
    for x1, x2, y, lbl, col, dash in steps:
        svg.extend(_svg_arrow(x1, y, x2, y, lbl, rng, color=col, dashed=dash, label_dy=-11))

    svg.append('  <rect x="28" y="340" width="1264" height="24" rx="4" fill="#FEF3C7" stroke="#B45309" stroke-width="1.2"/>')
    svg.append(f'  <text x="42" y="356" font-family="{FONT}" font-size="12" font-weight="700" fill="#92400E">WORKFLOW 2 — READ-ONLY INCIDENT DIAGNOSTICS OVER FASTMCP (MAX 6 HOPS, HUMAN APPROVAL REQUIRED)</text>')

    steps2 = [
        (110, 360, 392, "5. list_recent_commits + error_rate + query_structured_logs + deps (4 hops)", "#0369A1", False),
        (110, 360, 430, "6. get_commit_diff(suspect_sha) x2 (<= 6 hops hard cap)", "#0369A1", False),
        (360, 620, 468, "7. Correlate deploy diff + log line IDs -> IncidentDiagnosticBrief", "#0284C7", False),
        (620, 1165, 506, "8. Return commit SHA + cited log IDs + dry-run rollback (HUMAN APPROVAL)", "#DC2626", False),
    ]
    for x1, x2, y, lbl, col, dash in steps2:
        svg.extend(_svg_arrow(x1, y, x2, y, lbl, rng, color=col, dashed=dash, label_dy=-11))

    svg.append("</svg>")
    excalidraw = {
        "type": "excalidraw",
        "version": 2,
        "source": "pr-verify-incident-agent",
        "elements": elements,
        "appState": {"viewBackgroundColor": "#F8FAFC", "gridSize": 24},
        "files": {},
    }
    return excalidraw, "\n".join(svg)


def main() -> None:
    arch_ex, arch_svg = build_architecture_diagram()
    seq_ex, seq_svg = build_sequence_diagram()

    (DOCS_DIR / "architecture.excalidraw").write_text(json.dumps(arch_ex, indent=2), encoding="utf-8")
    (DOCS_DIR / "architecture.svg").write_text(arch_svg, encoding="utf-8")
    (DOCS_DIR / "sequence_diagram.excalidraw").write_text(json.dumps(seq_ex, indent=2), encoding="utf-8")
    (DOCS_DIR / "sequence_diagram.svg").write_text(seq_svg, encoding="utf-8")

    for name in ("architecture.svg", "architecture.excalidraw", "sequence_diagram.svg", "sequence_diagram.excalidraw"):
        shutil.copy2(DOCS_DIR / name, WEB_DIR / name)
    print("Generated Excalidraw architecture & sequence diagrams in docs/ and web/")


if __name__ == "__main__":
    main()
