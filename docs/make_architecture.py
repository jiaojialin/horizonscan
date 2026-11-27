"""Draws docs/architecture.png with Pillow. Run: .venv/bin/python docs/make_architecture.py"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1800, 1060
BG, FG, MUTED, LINE = "#fbfaf7", "#1f2328", "#5f6770", "#9aa3ad"
AGENT, AGENT_LINE = "#dbe7f3", "#2f5d8a"
CODE, CODE_LINE = "#ffffff", "#8a939c"
STORE, STORE_LINE = "#f1ede4", "#8c7a5b"


def font(size: int, bold: bool = False):
    for path in ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size, index=1 if bold and path.endswith(".ttc") else 0)
        except OSError:
            continue
    return ImageFont.load_default()


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
F_T, F_B, F_S, F_H = font(19, True), font(15), font(13), font(28, True)
boxes: dict[str, tuple[int, int, int, int]] = {}


def box(key, x, y, w, h, title, lines, kind="code"):
    fill, outline = {"agent": (AGENT, AGENT_LINE), "code": (CODE, CODE_LINE), "store": (STORE, STORE_LINE)}[kind]
    d.rounded_rectangle([x, y, x + w, y + h], radius=12, fill=fill, outline=outline, width=2)
    d.text((x + 14, y + 10), title, font=F_T, fill=FG)
    for i, line in enumerate(lines):
        d.text((x + 14, y + 38 + i * 20), line, font=F_S, fill=MUTED)
    boxes[key] = (x, y, w, h)


def anchor(key, side):
    x, y, w, h = boxes[key]
    return {"l": (x, y + h // 2), "r": (x + w, y + h // 2), "t": (x + w // 2, y), "b": (x + w // 2, y + h)}[side]


def arrow(a, b, label="", dashed=False, color=LINE):
    (x1, y1), (x2, y2) = a, b
    if dashed:
        n = max(1, int(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 // 12))
        for i in range(0, n, 2):
            t0, t1 = i / n, min(1, (i + 1) / n)
            d.line([(x1 + (x2 - x1) * t0, y1 + (y2 - y1) * t0), (x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1)],
                   fill=color, width=2)
    else:
        d.line([a, b], fill=color, width=2)
    import math

    ang = math.atan2(y2 - y1, x2 - x1)
    for s in (-1, 1):
        d.line([b, (x2 - 12 * math.cos(ang + s * 0.4), y2 - 12 * math.sin(ang + s * 0.4))], fill=color, width=2)
    if label:
        tw = d.textlength(label, font=F_S)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        if abs(y2 - y1) < 8:  # horizontal: centred above the line
            d.text((mx - tw / 2, my - 19), label, font=F_S, fill=MUTED)
        else:
            d.text((mx + 8, my - 8), label, font=F_S, fill=MUTED)


def polyline(points, label="", dashed=True):
    for a, b in zip(points[:-2], points[1:-1]):
        arrow_line(a, b, dashed)
    arrow(points[-2], points[-1], dashed=dashed)
    if label:
        x, y = points[1]
        d.text((x - d.textlength(label, font=F_S) - 6, y - 18), label, font=F_S, fill=MUTED)


def arrow_line(a, b, dashed):
    (x1, y1), (x2, y2) = a, b
    n = max(1, int(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 // 12))
    for i in range(0, n, 2 if dashed else 1):
        t0, t1 = i / n, min(1, (i + 1) / n)
        d.line([(x1 + (x2 - x1) * t0, y1 + (y2 - y1) * t0), (x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1)],
               fill=LINE, width=2)


d.text((40, 26), "HorizonScan architecture", font=F_H, fill=FG)
d.text((40, 64), "Shaded boxes are LLM agents. Everything else is deterministic code or storage. "
       "The LangChain orchestrator runs the arrows between the stages.", font=F_B, fill=MUTED)

# Orchestrator band
d.rounded_rectangle([30, 110, W - 30, 830], radius=16, outline="#c9c2b3", width=2)
d.text((48, 118), "LangChain (LCEL) orchestrator · one run per profile, in its own worker process · budgets: "
       "20 synthesis calls, 60 calls per run", font=F_S, fill=MUTED)

box("sched", 60, 160, 250, 110, "Scheduler", ["APScheduler in the web app", "checks every hour", "starts due profiles"])
box("ingest", 370, 150, 420, 160, "Ingestion worker", ["11 sources: arXiv, Semantic Scholar, GitHub,",
                                                       "OpenReview, Hugging Face, Arena, Artificial",
                                                       "Analysis, Hacker News, YouTube, RSS, Anthropic",
                                                       "expand, citation hops, link, parse (arXiv HTML",
                                                       "> Docling > abstract), hold back, dedup, embed"])
box("chroma", 860, 150, 270, 90, "ChromaDB", ["one collection, cosine", "topic/date/section metadata"], "store")
box("sqlite", 860, 255, 270, 90, "SQLite (WAL)", ["profiles, plans, runs, traces,", "branches, reviews, feedback"], "store")
box("cluster", 60, 360, 300, 120, "Theme clustering", ["similarity + link graph", "Louvain, fixed seed",
                                                       "size and growth across runs", "labels: Claude Haiku 5.5"])
box("planner", 420, 360, 360, 140, "Retrieval Planner", ["Claude Sonnet 5.5, ReAct loop",
                                                         "top 3 themes, filtered MMR (5 each)",
                                                         "relevance gate 0.72, 3 rephrases",
                                                         "follow-up tools (10 per run)"], "agent")
box("gen", 860, 380, 300, 120, "Thought Generator", ["Claude Opus 5.5 (CrewAI agent)", "outlines > mappings > draft",
                                                     "every claim cites a chunk"], "agent")
box("critic", 1230, 380, 300, 120, "Critic", ["Claude Opus 5.5 (CrewAI agent)", "rubric 0.5 / 0.3 / 0.2",
                                              "prunes below 0.72"], "agent")
box("mcp", 1010, 560, 380, 100, "Branch-state MCP server", ["create_node · record_score · prune_node ·",
                                                            "get_active_beam (SQLite, stdio)"])
box("beam", 420, 560, 360, 100, "Beam controller", ["depth 3, beam 2, branching 3-2-1",
                                                    "tie rule, one backtrack, call budget"])
box("check", 60, 700, 300, 110, "Output checker", ["numbers and IDs in cited chunks",
                                                   "cautious wording, drops failures"])
box("route", 420, 700, 360, 110, "Review triggers + digest", ["near threshold, disagreement, new-best,",
                                                              "fallback summary, run report"])
box("notify", 860, 700, 270, 110, "Notifier", ["one email per run outcome", "over SMTP"])
box("feedback", 1230, 700, 300, 110, "Feedback store", ["ratings and noise flags", "preference weights 0.5-1.5"])

box("web", 60, 870, 760, 150, "Web app (Dash, 127.0.0.1)", ["Summary · Topics · Review · Runs · Evaluation · Tools · Settings",
                                                            "keys in the OS keychain (or a private file), never shown in full",
                                                            "the user types no commands and no IDs"])
box("assist", 900, 880, 420, 130, "Topic assistant", ["Claude Sonnet 5.5, one call per reply",
                                                        "drafts a topic, never saves",
                                                        "sees no harvested text"], "agent")
box("user", 1400, 880, 360, 130, "User", ["approves the search plan once", "reads digests, rates items,",
                                          "decides held cases"], "store")

arrow(anchor("sched", "r"), anchor("ingest", "l"), "due")
arrow(anchor("ingest", "r"), anchor("chroma", "l"))
d.text((796, 166), "only writer", font=F_S, fill=MUTED)
arrow((790, 280), anchor("sqlite", "l"))
arrow(anchor("ingest", "b")[::1], (210, 360), "new items")
arrow((360, 430), (420, 430), "themes")
arrow((780, 440), (860, 440), "15 chunks")
arrow((1160, 440), (1230, 440), "branches")
arrow((1230, 470), (1160, 470), "scores", dashed=True)
arrow(anchor("gen", "b"), (1100, 560), dashed=True)
arrow(anchor("critic", "b"), (1300, 560), dashed=True)
arrow(anchor("beam", "r"), anchor("mcp", "l"), "tree")
arrow((600, 500), anchor("beam", "t"))
arrow(anchor("beam", "b"), (210, 700), "best draft")
arrow(anchor("check", "r"), anchor("route", "l"))
arrow(anchor("route", "r"), anchor("notify", "l"))
polyline([(1380, 700), (1380, 680), (800, 680), (800, 470), (780, 470)], "preference weights")
arrow(anchor("assist", "l"), anchor("web", "r"), "draft")
arrow(anchor("user", "l"), anchor("assist", "r"))
arrow((1580, 880), anchor("feedback", "b"), "ratings")

out = Path(__file__).parent / "architecture.png"
img.save(out)
print(out)
