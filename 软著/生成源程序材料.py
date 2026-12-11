# -*- coding: utf-8 -*-
"""生成软著登记用《源程序鉴别材料》PDF。

登记要求（中国版权保护中心）：
  - 源程序前 30 页＋后 30 页（共 60 页；不足 60 页全交）；
  - 每页不少于 50 行（结束页可少）；
  - 页眉标注软件全称＋版本号，右上角连续页码；
  - PDF 纵向；优先业务逻辑代码，排除测试与第三方库。

本脚本把 memory_core 核心包＋backend 业务代码＋离线评测模块按依赖顺序拼接，
以等宽字体（ASCII）＋微软雅黑（中文注释）逐行排版，长行按页宽软换行，
每页固定 50 个显示行；再取前 30 页与后 30 页、重编连续页码输出。
最后一页右下角按规范补「内容由 AI 生成」标识。

运行（系统 Python，需 PyMuPDF/pypdf）：
    python 软著/生成源程序材料.py
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import fitz  # PyMuPDF

REPO = Path(__file__).resolve().parents[1]
SKILL_SCRIPTS = Path(
    r"C:/Users/syx22/AppData/Local/Qianwen/User Data/qwen-agent/O865sRyrtI/skills/pdf/scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS))
from ai_label import add_ai_generated_label  # noqa: E402

SOFTWARE = "界记多身份智能体记忆隔离中间件软件 V1.0"
OUTPUT = REPO / "软著" / "界记源程序鉴别材料.pdf"

# 选材：核心包全部 + 后端业务代码 + 驱动 /api/wiki/demo 的离线评测模块。
# 排除 tests、第三方库、paper/output 等实验产物与 5 行兼容别名。
FILES = [
    "memory_core/__init__.py",
    "memory_core/model_config.py",
    "memory_core/state_engine.py",
    "memory_core/prompts.py",
    "memory_core/write_recovery.py",
    "memory_core/planning_constraints.py",
    "memory_core/appointment_reference.py",
    "memory_core/ingest_turns.py",
    "memory_core/handoffs.py",
    "memory_core/agent.py",
    "memory_core/api.py",
    "memory_core/mcp_server.py",
    "backend/app.py",
    "backend/memory_service.py",
    "backend/wiki_api.py",
    "backend/llm_service.py",
    "backend/constraint_schema.py",
    "backend/constraint_checker.py",
    "backend/migrate_v1_to_v2.py",
    "backend/seed_data.py",
    "backend/wiki_state/baseline_runner.py",
    "backend/wiki_state/day_fixture.py",
    "backend/wiki_state/eval_day_sim.py",
]

CONSOLA = "C:/Windows/Fonts/consola.ttf"
YAHEI = "C:/Windows/Fonts/msyh.ttc"

PAGE_W, PAGE_H = fitz.paper_size("a4")  # 595 x 842 pt，纵向
LEFT, RIGHT = 48, 48
HEADER_Y = 40
RULE_Y = 50
FIRST_BASELINE = 78
LINE_H = 14.4
LINES_PER_PAGE = 50
FONT_SIZE = 9.0
MAX_W = PAGE_W - LEFT - RIGHT

F_CONS = fitz.Font(fontfile=CONSOLA)
F_YH = fitz.Font(fontfile=YAHEI)


def runs(text: str) -> list[tuple[str, bool]]:
    """按字体把一行切成连续段：ASCII 用等宽 Consolas，其余用微软雅黑。"""
    out: list[tuple[str, bool]] = []
    for ch in text:
        ascii_ = ord(ch) < 128
        if out and out[-1][1] == ascii_:
            out[-1] = (out[-1][0] + ch, ascii_)
        else:
            out.append((ch, ascii_))
    return out


def run_width(text: str, ascii_: bool) -> float:
    font = F_CONS if ascii_ else F_YH
    return font.text_length(text, FONT_SIZE)


def line_width(text: str) -> float:
    return sum(run_width(t, a) for t, a in runs(text))


def wrap(line: str) -> list[str]:
    """把一行源码按页宽软换行为若干显示行；保留空行。"""
    line = line.replace("\t", "    ").rstrip("\n")
    if not line:
        return [""]
    if line_width(line) <= MAX_W:
        return [line]
    out, cur, cur_w = [], "", 0.0
    for ch in line:
        ascii_ = ord(ch) < 128
        font = F_CONS if ascii_ else F_YH
        w = font.text_length(ch, FONT_SIZE)
        if cur_w + w > MAX_W and cur:
            out.append(cur)
            cur, cur_w = "", 0.0
        cur += ch
        cur_w += w
    if cur:
        out.append(cur)
    return out


def collect_display_lines() -> tuple[list[str], int]:
    display: list[str] = []
    source_lines = 0
    for index, rel in enumerate(FILES):
        text = (REPO / rel).read_text(encoding="utf-8")
        rows = text.splitlines()
        source_lines += len(rows)
        if index > 0:
            display.append(f"# ---------- {rel} ----------")
        for row in rows:
            # 登记口径：大面积空行不计行数；剔除空行保证每页足额代码行。
            if not row.strip():
                continue
            display.extend(wrap(row))
    return display, source_lines


def draw_runs(page, x: float, y: float, text: str) -> None:
    for segment, ascii_ in runs(text):
        name, file = ("cons", CONSOLA) if ascii_ else ("yh", YAHEI)
        page.insert_text((x, y), segment, fontname=name, fontfile=file,
                         fontsize=FONT_SIZE, color=(0, 0, 0))
        x += run_width(segment, ascii_)


def render(pages: list[list[str]], out: Path) -> None:
    doc = fitz.open()
    for number, lines in enumerate(pages, start=1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        # 页眉：软件全称＋版本号（左），连续页码（右上角）
        page.insert_text((LEFT, HEADER_Y), SOFTWARE, fontname="yh", fontfile=YAHEI,
                         fontsize=9, color=(0, 0, 0))
        label = f"第 {number} 页"
        lw = F_YH.text_length(label, 9)
        page.insert_text((PAGE_W - RIGHT - lw, HEADER_Y), label, fontname="yh",
                         fontfile=YAHEI, fontsize=9, color=(0, 0, 0))
        page.draw_line((LEFT, RULE_Y), (PAGE_W - RIGHT, RULE_Y),
                       color=(0.55, 0.55, 0.55), width=0.5)
        for i, line in enumerate(lines):
            if line:
                draw_runs(page, LEFT, FIRST_BASELINE + i * LINE_H, line)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    add_ai_generated_label(str(out))


def main() -> None:
    display, source_lines = collect_display_lines()
    total_pages = math.ceil(len(display) / LINES_PER_PAGE)
    chunks = [display[i:i + LINES_PER_PAGE]
              for i in range(0, len(display), LINES_PER_PAGE)]
    if total_pages <= 60:
        selected = chunks
        note = f"不足 60 页，全部提交（{total_pages} 页）"
    else:
        selected = chunks[:30] + chunks[-30:]
        note = f"共 {total_pages} 页，取前 30 页＋后 30 页，重编为 60 页"
    render(selected, OUTPUT)
    print(f"软件名称：{SOFTWARE}")
    print(f"选材文件：{len(FILES)} 个；源码行数：{source_lines}；显示行数：{len(display)}")
    print(f"排版：每页 {LINES_PER_PAGE} 行；{note}")
    print(f"输出：{OUTPUT}")
    print(f"实际页数：{len(selected)}")


if __name__ == "__main__":
    main()