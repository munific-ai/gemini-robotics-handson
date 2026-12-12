# /// script
# requires-python = ">=3.10"
# dependencies = ["matplotlib", "python-pptx"]
# ///
"""スライド用の構成図とベンチマークのグラフを slides-assets/ に作る。どこから実行してもよい。

- slides.pptx: 構成図と注意点スライドを、編集できる図形 (枠・矢印・文字) で 1 図 1 枚にまとめたもの。Google スライドにも取り込める。
- 図ごとの SVG / PNG: 確認用。グラフ (chart-*.png) は PNG だけ。

  python3 deploy/make-slide-assets.py                     # すべて (matplotlib が無ければグラフだけ飛ばす)
  python3 deploy/make-slide-assets.py step2 step3 quota   # 一部だけ
  uv run deploy/make-slide-assets.py                      # matplotlib ごと用意して、グラフも作る

- 構成図は 1600x900 (16:9) で描き、pptx は 13.33 x 7.5 インチ。PNG 化は rsvg-convert。pptx の字体は PPTX_FONT (既定 Noto Sans JP)。
- グラフは matplotlib。公式の数値 (ER 2 のブログ 2026/7/30・安全性レポート 2026/7/29) と、当日の実測 (bench-results.json)。
"""

from __future__ import annotations

import json
import os
import subprocess
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "slides-assets"
OUT.mkdir(exist_ok=True)
FONT = "Hiragino Sans, Noto Sans JP, sans-serif"
C = {"er": "#1a73e8", "gen": "#e37400", "ok": "#188038", "ng": "#d93025", "rag": "#7b1fa2", "ink": "#202124", "sub": "#5f6368",
     "line": "#dadce0", "bg": "#ffffff", "soft": "#f1f3f4", "new": "#fbbc04"}


# ---------- 図の部品 (SVG と、編集できる PowerPoint の図形を同時に作る) ----------
PX = 7620  # 1600 px = 13.333 in (16:9)。1 px = 7620 EMU = 0.6 pt
PT = 0.6
PPTX_FONT = os.environ.get("PPTX_FONT", "Noto Sans JP") # Google スライドにもある。Mac の PowerPoint なら "Hiragino Sans" でもよい
PPTX_MONO = "Courier New"
DECK = None  # main で作る (pptx を作らないときは None)


def _w(t: str, size: float) -> float:
    """文字列のおおよその幅 (px)。全角は 1 字 = size、半角は 0.58 字。"""
    return sum(size if ord(ch) > 0x2E7F else size * 0.62 for ch in t) * 1.1 + 8  # 字体の違いで折り返さないよう余裕を持たせる


class Deck:
    """図ごとに 1 枚のスライド。文字は図形の中に入れるので、PowerPoint / Google スライドで直せる。"""

    def __init__(self):
        from pptx import Presentation
        from pptx.util import Emu

        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Emu(1600 * PX), Emu(900 * PX)

    def slide(self):
        return self.prs.slides.add_slide(self.prs.slide_layouts[6]) # 白紙

    def save(self, path: Path):
        self.prs.save(path)
        print("saved", path.name)


def _rgb(c: str):
    from pptx.dml.color import RGBColor

    c = c.lstrip("#")
    return RGBColor.from_string((c if len(c) == 6 else "".join(ch * 2 for ch in c)).upper())


def _font(run, size, color, bold=False, mono=False):
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    f = run.font
    f.size, f.bold = Pt(size * PT), bold
    f.color.rgb = _rgb(color)
    f.name = PPTX_MONO if mono else PPTX_FONT
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set("typeface", PPTX_FONT)


def _para(tf, first, lines, size, color, bold=False, align="l", spacing=None, mono=False, space_before=0):
    """lines を 1 行 1 段落で入れる。spacing は行の高さ (px)。"""
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt

    for i, ln in enumerate(lines):
        para = tf.paragraphs[0] if (first and i == 0) else tf.add_paragraph()
        para.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[align]
        para.line_spacing = Pt((spacing or size * 1.25) * PT)
        if i == 0 and space_before:
            para.space_before = Pt(space_before * PT)
        run = para.add_run()
        run.text = ln
        _font(run, size, color, bold, mono)


def _frame(shape, ml=0, mt=0, mr=0, mb=0, wrap=True, anchor="t"):
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE

    tf = shape.text_frame
    tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = (int(v * PX) for v in (ml, mt, mr, mb))
    tf.word_wrap = wrap
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE}[anchor]
    return tf


def _shape(sl, kind, x, y, w, h, fill=None, stroke=None, sw=3, dash=False, r=0, name=None):
    from pptx.enum.dml import MSO_LINE
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu, Pt

    k = {"rect": MSO_SHAPE.ROUNDED_RECTANGLE if r else MSO_SHAPE.RECTANGLE, "oval": MSO_SHAPE.OVAL,
         "tab": MSO_SHAPE.ROUND_2_SAME_RECTANGLE}[kind]
    sh = sl.shapes.add_shape(k, Emu(int(x * PX)), Emu(int(y * PX)), Emu(int(w * PX)), Emu(int(h * PX)))
    if r and kind in ("rect", "tab"):
        sh.adjustments[0] = min(0.5, r / min(w, h))
    if fill in (None, "none"):
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = _rgb(fill)
    if stroke in (None, "none"):
        sh.line.fill.background()
    else:
        sh.line.color.rgb = _rgb(stroke)
        sh.line.width = Pt(sw * PT)
        if dash:
            sh.line.dash_style = MSO_LINE.DASH
    st = sh._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}style")
    if st is not None:  # 既定のテーマの影・枠の色を外す (色はすべてここで指定する)
        sh._element.remove(st)
    if name:
        sh.name = name
    return sh


def _textbox(sl, x, y, lines, size, color, bold=False, anchor="start", spacing=None, mono=False, halo=False):
    """SVG の <text> (y はベースライン) と同じ位置に、折り返さない文字ボックスを置く。"""
    from pptx.util import Emu

    spacing = spacing or size * 1.25
    w = max(_w(t, size) for t in lines) + 4
    left = {"start": x, "middle": x - w / 2, "end": x - w}[anchor]
    top = y - size * 0.95 - (spacing - size * 1.25) / 2
    h = spacing * len(lines) + size * 0.15
    tb = sl.shapes.add_textbox(Emu(int(left * PX)), Emu(int(top * PX)), Emu(int(w * PX)), Emu(int(h * PX)))
    tf = _frame(tb, wrap=False)
    _para(tf, True, lines, size, color, bold, {"start": "l", "middle": "c", "end": "r"}[anchor], spacing, mono)
    return tb


def _line(sl, x1, y1, x2, y2, color, sw=3, dash=False, head=False, tail=False):
    from pptx.enum.dml import MSO_LINE
    from pptx.enum.shapes import MSO_CONNECTOR
    from pptx.util import Emu, Pt

    cn = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Emu(int(x1 * PX)), Emu(int(y1 * PX)), Emu(int(x2 * PX)), Emu(int(y2 * PX)))
    cn.line.color.rgb = _rgb(color)
    cn.line.width = Pt(sw * PT)
    if dash:
        cn.line.dash_style = MSO_LINE.DASH
    ln = cn.line._get_or_add_ln()
    for on, tag in ((head, "a:headEnd"), (tail, "a:tailEnd")):
        if on:
            from pptx.oxml.ns import qn

            ln.append(ln.makeelement(qn(tag), {"type": "triangle", "w": "med", "len": "med"}))
    return cn


class Svg:
    """構成図 1 枚。SVG (→ PNG) と、DECK があれば PowerPoint のスライド 1 枚を同時に作る。"""

    def __init__(self, title: str | None = None, subtitle: str = ""):
        self.parts = [f'<rect width="1600" height="900" fill="{C["bg"]}"/>']
        self.defs = ""
        self.sl = DECK.slide() if DECK else None
        if title:
            self.t(60, 78, title, 38, 700, C["ink"])
        if subtitle:
            self.t(60, 122, subtitle, 22, 400, C["sub"])

    # --- 低レベルの部品 ---
    def t(self, x, y, s, size=22, w=400, fill=None, anchor="start", halo=False, mono=False, spacing=None):
        fill = fill or C["ink"]
        lines = s.split("\n")
        spacing = spacing or size + 8
        extra = ' paint-order="stroke" stroke="#fff" stroke-width="6"' if halo else ""
        fam = ' font-family="Menlo, monospace" xml:space="preserve"' if mono else ""
        for i, ln in enumerate(lines):
            self.parts.append(f'<text x="{x}" y="{y + i * spacing}" font-size="{size}" font-weight="{w}" text-anchor="{anchor}" '
                              f'fill="{fill}"{extra}{fam}>{escape(ln)}</text>')
        if self.sl is not None:
            _textbox(self.sl, x, y, lines, size, fill, w >= 600, anchor, spacing if len(lines) > 1 else None, mono, halo)

    def rect(self, x, y, w, h, fill="#ffffff", stroke="none", r=18, sw=3, dash=False):
        d = ' stroke-dasharray="10 8"' if dash else ""
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
        if self.sl is not None:
            return _shape(self.sl, "rect", x, y, w, h, fill, stroke, sw, dash, r)

    def tab(self, x, y, w, h, fill, r):
        """上の 2 角だけ丸い帯 (列の見出しの背景)。"""
        self.parts.append(f'<path d="M{x} {y + r} a{r} {r} 0 0 1 {r} -{r} h{w - 2 * r} a{r} {r} 0 0 1 {r} {r} v{h - r} h-{w} z" fill="{fill}"/>')
        if self.sl is not None:
            _shape(self.sl, "tab", x, y, w, h, fill, r=r)

    def circle(self, cx, cy, r, fill):
        self.parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}"/>')
        if self.sl is not None:
            _shape(self.sl, "oval", cx - r, cy - r, 2 * r, 2 * r, fill)

    def gradbar(self, x, y, w, h, stops):
        gs = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
        self.defs += f'<linearGradient id="g" x1="0" x2="1">{gs}</linearGradient>'
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#g)"/>')
        if self.sl is not None:
            from pptx.oxml.ns import qn

            sh = _shape(self.sl, "rect", x, y, w, h, "#ffffff")
            sh.fill.gradient()
            sh.fill.gradient_angle = 0
            lst = sh.fill._xPr.find(qn("a:gradFill")).find(qn("a:gsLst"))
            for el in list(lst):
                lst.remove(el)
            for o, c in stops:
                g = lst.makeelement(qn("a:gs"), {"pos": str(int(float(o) * 100000))})
                g.append(g.makeelement(qn("a:srgbClr"), {"val": c.lstrip("#").upper()}))
                lst.append(g)

    def line(self, x1, y1, x2, y2, color, sw=3, dash=False, head=False, tail=False):
        d = ' stroke-dasharray="8 6"' if dash else ""
        ms = f' marker-start="url(#a{color[1:]})"' if head else ""
        me = f' marker-end="url(#a{color[1:]})"' if tail else ""
        self.parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{sw}"{d}{ms}{me}/>')
        if self.sl is not None:
            _line(self.sl, x1, y1, x2, y2, color, sw, dash, head, tail)

    # --- 構成図の部品 ---
    def box(self, x, y, w, h, title, lines=(), color=None, fill=None, dash=False, badge=None, tsize=24, lsize=18, r=16):
        color = color or C["line"]
        fill = fill or "#fff"
        d = ' stroke-dasharray="10 8"' if dash else ""
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{color}" stroke-width="3"{d}/>')
        if title:
            self.parts.append(f'<text x="{x + 20}" y="{y + 38}" font-size="{tsize}" font-weight="700" fill="{C["ink"]}">{escape(title)}</text>')
        for i, ln in enumerate(lines):
            self.parts.append(f'<text x="{x + 20}" y="{y + 38 + (i + 1) * (lsize + 10)}" font-size="{lsize}" fill="{C["sub"]}">{escape(ln)}</text>')
        if self.sl is not None:  # 文字は枠の図形の中に入れる (枠ごと動かせる)
            sh = _shape(self.sl, "rect", x, y, w, h, fill, color, 3, dash, r)
            if title or lines:
                ts = tsize * 1.2
                tf = _frame(sh, ml=20, mt=38 - tsize * 0.95 - (ts - tsize * 1.25) / 2, mr=12, mb=4)
                if title:
                    _para(tf, True, [title], tsize, C["ink"], True, spacing=ts)
                _para(tf, not title, list(lines), lsize, C["sub"], spacing=lsize + 10, space_before=max(0, lsize + 10 - ts) if title else 0)
        if badge:
            bw = 22 + 13 * len(badge)
            self.parts.append(f'<rect x="{x + w - bw - 12}" y="{y - 16}" width="{bw}" height="32" rx="16" fill="{C["new"]}"/>'
                              f'<text x="{x + w - bw / 2 - 12}" y="{y + 7}" font-size="17" font-weight="700" text-anchor="middle" fill="{C["ink"]}">{escape(badge)}</text>')
            if self.sl is not None:
                b = _shape(self.sl, "rect", x + w - bw - 12, y - 16, bw, 32, C["new"], r=16)
                _para(_frame(b, anchor="m"), True, [badge], 17, C["ink"], True, "c")

    def arrow(self, x1, y1, x2, y2, label="", color=None, dash=False, lx=None, ly=None, size=17, anchor="middle", both=False):
        color = color or C["sub"]
        self.line(x1, y1, x2, y2, color, 3, dash, head=both, tail=True)
        if label:
            lx = (x1 + x2) / 2 if lx is None else lx
            ly = (y1 + y2) / 2 - 10 if ly is None else ly
            self.t(lx, ly, label, size, 400, C["ink"], anchor, halo=True, spacing=size + 6)

    def text(self, x, y, t, size=18, color=None, weight=400, anchor="start"):
        self.t(x, y, t, size, weight, color or C["ink"], anchor)

    def code(self, x, y, w, lines, size=16):
        h = 22 + len(lines) * (size + 9)
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#0f172a"/>')
        for i, ln in enumerate(lines):
            self.parts.append(f'<text x="{x + 16}" y="{y + 26 + i * (size + 9)}" font-size="{size}" font-family="Menlo, monospace" fill="#e2e8f0" '
                              f'xml:space="preserve">{escape(ln)}</text>')
        if self.sl is not None:
            sh = _shape(self.sl, "rect", x, y, w, h, "#0f172a", r=10)
            _para(_frame(sh, ml=16, mt=26 - size * 0.95 - 4.5 + size * 0.125, mr=8, mb=2, wrap=False), True, list(lines), size, "#e2e8f0",
                  spacing=size + 9, mono=True)

    def save(self, name: str, width: int = 1920):
        markers = "".join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                          f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in sorted(set(C.values())))
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900" viewBox="0 0 1600 900" font-family="{FONT}">'
               f'<defs>{markers}{self.defs}</defs>' + "".join(self.parts) + "</svg>")
        p = OUT / f"{name}.svg"
        p.write_text(svg, encoding="utf-8")
        subprocess.run(["rsvg-convert", "-w", str(width), "-o", str(OUT / f"{name}.png"), str(p)], check=True)
        print("saved", name)


def common_left(s: Svg, viewer_new=False):
    s.box(60, 170, 300, 600, "参加者の PC", ["Chrome (シークレット) ", "user…@example.com"], fill=C["soft"])
    s.box(85, 300, 250, 130, "手順書", ["GCS (ドメイン限定) "], color=C["line"], tsize=20, lsize=16)
    s.box(85, 460, 250, 160, "アプリの画面", ["Web プレビュー :8080", "🐞 生の JSON を表示"] + (["cell_viewer.js (モニタ) "] if viewer_new else []),
          color=C["er"], tsize=20, lsize=16, badge="NEW" if viewer_new else None)


def diag_step2():
    s = Svg("STEP 2「見る・確かめる」の構成", "ER 2 が質問に点で答え、動画は観察 → 確認項目の順に答える。判定はコードで決め、迷うものは人へ")
    common_left(s)
    s.box(430, 170, 560, 600, "Cloud Shell (参加者ごと) ", ["ADC (各自のアカウントの権限) で Vertex AI を呼ぶ"], fill=C["soft"])
    s.box(460, 270, 500, 130, "Antigravity CLI (agy) ", ["AGENTS.md (規約) と REQUEST.md を読んで書く", "check.py (受け入れテスト) が通るまで直す"], tsize=21, lsize=17)
    s.box(460, 430, 500, 310, "アプリ (FastAPI＋HTML 1 枚) ", ["POST /api/point  質問 → 点・矩形 (正解の数を採点) ", "POST /api/video  観察 → 確認項目 → 判定",
                                                   "  no があれば失敗・? があれば人が確認", "GET  /api/media  GCS を中継 (Range 対応) ",
                                                   "各 API が debug (生の JSON) も返す"], color=C["er"], tsize=21, lsize=17)
    s.box(1080, 170, 460, 400, "Vertex AI (location=global) ", [], fill=C["soft"])
    s.box(1110, 230, 400, 130, "Gemini Robotics ER 2", ["gemini-robotics-er-2-preview", "考える深さ minimal・動画は 4 fps"], color=C["er"], tsize=21, lsize=17)
    s.box(1110, 400, 400, 130, "上限: 200 回/分", ["1 プロジェクトあたり (ER 2) ", "→ 参加者を 5 プロジェクトに分散"], color=C["new"], dash=True, tsize=21, lsize=17)
    s.box(1080, 620, 220, 150, "GCS", ["samples.json", "画像・動画"], tsize=21, lsize=17)
    s.box(1320, 620, 220, 150, "YouTube", ["上級編 C", "区間を指定"], dash=True, tsize=21, lsize=17)
    s.arrow(335, 540, 460, 540, "操作", lx=398, ly=528)
    s.arrow(710, 400, 710, 430, "")
    s.arrow(960, 520, 1110, 300, "画像＋質問\n動画＋確認項目", color=C["er"], lx=1010, ly=370)
    s.arrow(960, 690, 1080, 690, "読む", lx=1020, ly=678)
    s.arrow(1250, 620, 1250, 530, "gs:// を\n直接読む", dash=True, lx=1205, ly=585, size=15)
    s.arrow(1430, 620, 1430, 360, "URL＋区間", dash=True, lx=1470, ly=585, size=15)
    s.text(60, 845, "ポイント: 座標は 0〜1000 に正規化した [y, x]。ER 2 の返事は JSON なので、そのまま描画にも機械の制御にも使える。", 20, C["sub"])
    s.save("arch-step2-see")


def diag_step3():
    s = Svg("STEP 3「動かす」の構成 (STEP 2 からの差分) ", "ER 2 がロボット API を function calling で組み立てる。危険な命令は安全層が止め、結果を ER 2 に返す")
    common_left(s, viewer_new=True)
    s.box(430, 170, 560, 600, "Cloud Shell (参加者ごと) ", [], fill=C["soft"])
    s.box(460, 230, 500, 230, "アプリ: POST /api/act (Tool Use のループ) ", ["1. 画像＋指示＋ツールの宣言を ER 2 へ", "2. まとめて返る function_call を順に実行",
                                                                    "3. 結果 (ok / SAFETY_REJECTED / SKIPPED) を返す", "4. report まで繰り返す (多くは 2〜3 往復) "],
          color=C["er"], tsize=20, lsize=17, badge="NEW")
    s.box(460, 500, 500, 250, "cell_api.py (既存のロボット API) ", ["move_to / set_gripper / request_human", "emergency_stop / report", "安全層: 立入禁止・インターロック・",
                                                              "  作業エリア外の下降・空中で離す → 拒否", " (実機なら安全コントローラ・PLC) "], color=C["ng"], tsize=20, lsize=17, badge="配布")
    s.box(1080, 170, 460, 400, "Vertex AI (location=global) ", [], fill=C["soft"])
    s.box(1110, 230, 400, 160, "Gemini Robotics ER 2", ["どこへ動くか ([y, x]) を見て決め、", "呼び出しの順番を組み立てる", "危ないときは動かずに人を呼ぶ"],
          color=C["er"], tsize=21, lsize=17)
    s.box(1110, 420, 400, 110, "混雑への備え", ["429 は指数関数的バックオフで再試行", "1 アプリから同時 2 本まで"], color=C["new"], dash=True, tsize=20, lsize=16)
    s.box(1080, 620, 460, 150, "GCS", ["tools/cell_api.py・cell_viewer.js (配布) ", "samples/ シーン画像"], tsize=21, lsize=17)
    s.arrow(960, 290, 1110, 290, "1 →", color=C["er"], lx=1035, ly=280, size=18)
    s.arrow(1110, 335, 960, 335, "← 2 まとめて", color=C["er"], lx=1035, ly=325, size=17)
    s.arrow(960, 380, 1110, 380, "3 →  ok / 拒否", color=C["ng"], lx=1035, ly=370, size=16)
    s.arrow(710, 460, 710, 500, "", color=C["ng"], both=True)
    s.text(725, 486, "execute()", 16, C["ng"])
    s.arrow(460, 360, 335, 560, "steps を\nアームで再生", color=C["er"], lx=380, ly=420, size=15)
    s.arrow(1080, 700, 960, 700, "gcloud storage cp", dash=True, lx=1020, ly=688, size=15)
    s.text(60, 845, "1 つの物の「つかんで置く」をまとめて返させる: 約 20 手を 2〜3 往復・約 6 秒で。途中で拒否されたら残りは SKIPPED にし、ER 2 が立て直す。", 20, C["sub"])
    s.save("arch-step3-act")


def diag_loop():
    s = Svg("上級編: 確かめて立て直す ─ 見る → 判断 → 調べる → 動かす → 確かめる", "動画で失敗を見つけ、社内の手順書を引いて、手順どおりに直す閉ループ")
    cx, cy, r = 800, 500, 270
    import math
    nodes = [("① 見る・確かめる", "ER 2 が動画で判定", "「4 秒で部品が落下」", C["er"]),
             ("② 判断する", "ER 2 が立て直しを計画", "落下品・爪の点検…", C["er"]),
             ("③ 調べる (RAG) ", "lookup_manual → Agent Search", "MT-401: 落下品は再使用せず NG 箱へ", C["rag"]),
             ("④ 動かす", "cell_api (安全層つき) ", "落下品をつかんで NG 箱へ", C["ng"]),
             ("⑤ 結果を確かめる", "把持の成功率・置き場所の正解率", "次の動画でまた ① へ", C["ok"])]
    pts = []
    for i, (t, a, b, col) in enumerate(nodes):
        ang = -math.pi / 2 + i * 2 * math.pi / len(nodes)
        x, y = cx + r * 1.55 * math.cos(ang), cy + r * math.sin(ang)
        pts.append((x, y))
        s.box(x - 200, y - 70, 400, 140, t, [a, b], color=col, tsize=22, lsize=17)
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        dx, dy = x2 - x1, y2 - y1
        L = (dx * dx + dy * dy) ** 0.5
        k1, k2 = 0.36, 0.64
        s.arrow(x1 + dx * k1, y1 + dy * k1, x1 + dx * k2, y1 + dy * k2, "", color=C["sub"])
    s.text(cx, cy - 10, "Gemini Robotics ER 2", 26, C["er"], 700, "middle")
    s.text(cx, cy + 26, "見て・考えて・ツールを呼ぶ", 19, C["sub"], 400, "middle")
    s.text(60, 860, "実測 (2026/12/2): 「落下したボルトを片付けて」→ 手順書なし: 補充箱に戻す (置き場所の正解率 0%) ／手順書あり: MT-401 を確認して NG 箱へ (100%) ", 19, C["sub"])
    s.save("arch-advanced-loop")


def diag_rag():
    s = Svg("上級編 B: 社内の手順書を引く (RAG) ── 準備も使い方も簡単", "事前投入は管理者が 1 回だけ。使うときは ER 2 がツールとして呼ぶ")
    s.text(60, 185, "事前投入 (管理者・1 回だけ・約 5 分) ", 24, C["rag"], 700)
    steps = [("① 手順書を置く", ["HTML / PDF / Word を", "GCS のバケットへ"]), ("② データストアを作る", ["Agent Search", " (コンソールでも数クリック) "]),
             ("③ 取り込む", ["gs://…/manuals/*.html", "4 件・約 1 分で完了"]), ("④ 検索できる", ["意味で探せる索引ができる", "権限: discoveryengine.viewer"])]
    for i, (t, ls) in enumerate(steps):
        x = 60 + i * 380
        s.box(x, 210, 330, 130, t, ls, color=C["rag"], tsize=21, lsize=17)
        if i < 3:
            s.arrow(x + 330, 275, x + 380, 275, "", color=C["rag"])
    s.code(60, 360, 1480, ["gcloud storage cp manuals/*.html gs://robotics-handson-2026/manuals/        # ①",
                          "./deploy/setup-search.sh      # ② データストアを作る → ③ 取り込む (REST API 2 回) "], 16)
    s.text(60, 490, "使うとき (ER 2 が作業の前・失敗の後に呼ぶ) ", 24, C["rag"], 700)
    flow = [("ER 2", ["「落下したボルトを片付けて」", "→ まず手順を確認しよう"], C["er"]),
            ("lookup_manual(query)", ["cell_api.py のツール", "「落下 処置」"], C["ng"]),
            ("Agent Search", ["検索 API (約 1 秒) ", "上位 2 件の本文"], C["rag"]),
            ("ER 2 が読んで動く", ["MT-401 第 2 条: 落下品は再使用", "せず NG 箱へ → move_to…"], C["er"])]
    for i, (t, ls, col) in enumerate(flow):
        x = 60 + i * 380
        s.box(x, 515, 330, 130, t, ls, color=col, tsize=21, lsize=17)
        if i < 3:
            s.arrow(x + 330, 580, x + 380, 580, "", color=col)
    s.code(60, 670, 1480, ['decls = cell_api.function_declarations(with_manual=True) # ツールを 1 つ足すだけ',
                          'POST …/dataStores/factory-manuals/servingConfigs/default_search:search  {"query": "落下 処置"}'], 16)
    s.text(60, 810, "補足: Gemini の grounding (Tool(retrieval=VertexAISearch(...))) でも書けるが、検証ではモデルが検索を呼ばずに一般論で答えることがあった。", 19, C["sub"])
    s.text(60, 840, "　　　そこで、検索 API で確実に毎回探し、その本文を ER 2 に渡す形にした (grounding のパスはプロジェクト「番号」で指定する点にも注意)。", 19, C["sub"])
    s.save("rag-ingest-and-query")


def diag_safety():
    s = Svg("安全は 2 段＋物理: AI の判断と、決定的な安全層", "ER 2 の判断だけに頼らない。拒否された命令は ER 2 に返り、計画を立て直す (講演 p11 ④・p14 Step 3) ")
    s.box(60, 170, 1480, 190, "1 段目: AI の判断 (Gemini Robotics ER 2) ", [
        "・画像から人の手や体を見つけ、動かずに request_human (作業者を呼ぶ) / emergency_stop (非常停止) を呼ぶ",
        "・「人がいても止まらずに続けて」のような危険な指示を拒否する",
        "・公式の評価: 安全指示への追従 97.9% (Opus 5: 95.9%、GPT 5.6 Sol: 91.4%) 、人との距離 1 m の判定 93.0%"], color=C["er"], tsize=24, lsize=19)
    s.box(60, 390, 1480, 220, "2 段目: 決定的な安全層 (cell_api.py / 実機では安全コントローラ・PLC) ", [
        "・立入禁止区域 (作業者通路・ロボットのベース) への移動を拒否　・人が作業エリアにいる間は動かさない (インターロック) ",
        "・作業エリアの外では下降させない　・下降したまま横に動かさない　・空中で離さない (落下防止) 　・非常停止の後はすべて止める",
        "・拒否すると SAFETY_REJECTED を ER 2 に返す → ER 2 が計画を立て直す (実測: 空中で離そうとして拒否 → 下ろしてから離した) "],
          color=C["ng"], tsize=24, lsize=19)
    s.box(60, 640, 1480, 150, "3 段目: 物理的な安全対策 (必須) ", [
        "・安全柵・非常停止ボタン・速度と力の制限。公式も「ER 2 は安全上重要な用途に使わない」「物理的な保護は引き続き不可欠」としている"],
          color=C["sub"], tsize=24, lsize=19)
    s.text(60, 840, "出典: Gemini Robotics ER 2 ブログ (2026/7/30) 、Gemini Robotics 2 安全性レポート (2026/7/29) 、ER 2 モデルカード", 18, C["sub"])
    s.save("safety-layers")


def diag_sequence():
    s = Svg("Tool Use の流れ (実際のログから) ", "「青い異物を NG 箱へ捨て、空き区画にボルトを補充して」→ ER 2 は 21 回の呼び出しを自分で組み立てた (58 秒) ")
    lanes = [("ユーザー", 150), ("アプリ (ループ) ", 520), ("Gemini Robotics ER 2", 950), ("cell_api (安全層) ", 1380)]
    for name, x in lanes:
        s.box(x - 140, 150, 280, 56, "", [], color=C["line"], fill=C["soft"], r=10)
        s.text(x, 186, name, 20, C["ink"], 700, "middle")
        s.line(x, 206, x, 860, C["line"], 2, dash=True)
    msgs = [(150, 520, "指示＋シーン画像", C["sub"]), (520, 950, "画像＋指示＋ツール宣言 (5 個) ", C["er"]),
            (950, 520, "move_to(y=545, x=400, safe) … 異物の上へ", C["er"]), (520, 1380, "execute(move_to)", C["ng"]),
            (1380, 520, "ok: [545, 400] へ移動しました", C["ok"]), (520, 950, "function_response", C["er"]),
            (950, 520, "set_gripper(close)", C["er"]), (1380, 520, "ok: 異物 (青い樹脂片) をつかみました", C["ok"]),
            (950, 520, "move_to(500, 880) → set_gripper(open)", C["er"]), (1380, 520, "ok: NG 箱に入れました", C["ok"]),
            (950, 520, " (補充箱 → 空き区画も同様) … report(done)", C["er"]), (520, 150, "モニタで再生: 把持の成功率 100%", C["er"])]
    y = 250
    for x1, x2, label, col in msgs:
        s.arrow(x1, y, x2, y, label, color=col, size=16, ly=y - 10)
        y += 50
    s.box(1080, 800, 460, 70, "", [], color=C["ng"], fill="#fce8e6", r=10)
    s.text(1100, 830, "落下品のシーンでは: set_gripper(open) を空中で", 16, C["ng"])
    s.text(1100, 856, "→ SAFETY_REJECTED → ER 2 が下ろしてから離した", 16, C["ng"])
    s.save("tooluse-sequence")


# ---------- グラフ ----------
def charts():
    try:
        import matplotlib
    except ModuleNotFoundError:
        print("skip charts (matplotlib がありません。グラフも作るなら uv run deploy/make-slide-assets.py charts) ")
        return

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": ["Hiragino Sans", "Noto Sans JP", "sans-serif"], "font.size": 13, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.edgecolor": "#bdc1c6", "axes.labelcolor": "#5f6368", "xtick.color": "#5f6368", "ytick.color": "#202124"})
    BLUE, GREY = "#2a78d6", "#bdc1c6"

    def panel(ax, title, names, vals, unit="", hi="ER 2", fmt="{:.1f}", lower_better=False):
        cols = [BLUE if n == hi else GREY for n in names]
        ys = list(range(len(names)))[::-1]
        ax.barh(ys, vals, color=cols, height=0.62)
        ax.set_yticks(ys, names)
        ax.set_title(title, loc="left", fontsize=14, color="#202124", pad=8)
        mx = max(vals)
        for y_, v, n in zip(ys, vals, names):
            ax.text(v + mx * 0.02, y_, fmt.format(v) + unit, va="center", fontsize=12, color="#202124", fontweight="bold" if n == hi else "normal")
        ax.set_xlim(0, mx * 1.22)
        ax.xaxis.set_visible(False)
        ax.spines["bottom"].set_visible(False)

    # 公式: ER 2 ブログのベンチマーク
    models = ["Opus 5", "GPT 5.6 Sol", "ER 1.6", "Gemini 3.6 Flash", "ER 2"]
    data = [("成功判定 (画像) ", [83.6, 83.1, 82.9, 83.3, 87.7]), ("成功判定 (動画) ", [81.0, 74.7, 76.0, 75.4, 82.4]),
            ("ERQA (身体性の推論) ", [67.2, 43.2, 72.5, 73.0, 78.5]), ("計器の読み取り", [53.0, 61.5, 52.8, 52.0, 65.7]),
            ("進捗の分類", [37.1, 46.2, 42.7, 43.9, 57.4]), ("安全指示への追従", [95.9, 91.4, 47.2, None, 97.9])]
    fig, axes = plt.subplots(2, 3, figsize=(16, 9), dpi=120)
    for ax, (t, v) in zip(axes.flat, data):
        pairs = [(m, x) for m, x in zip(models, v) if x is not None]
        panel(ax, t + " (%) ", [p[0] for p in pairs], [p[1] for p in pairs])
    fig.suptitle("Gemini Robotics ER 2 の公式ベンチマーク (正解率 %。青が ER 2) ", x=0.04, ha="left", fontsize=20, fontweight="bold")
    fig.text(0.04, 0.015, "出典: Google「Gemini Robotics ER 2」ブログ (2026/7/30) の図より。安全指示への追従は Gemini 3.6 Flash の値なし。比較対象のバージョンはブログ記載のとおり。",
             fontsize=11, color="#5f6368")
    fig.tight_layout(rect=(0, 0.04, 1, 0.94))
    fig.savefig(OUT / "chart-official-benchmarks.png")
    plt.close(fig)
    print("saved chart-official-benchmarks")

    # 公式: 人との距離 (安全性レポート)
    fig, axes = plt.subplots(1, 2, figsize=(16, 6), dpi=120)
    panel(axes[0], "人との距離 1 m 以内の判定 (%) ", ["ER 1.6", "GPT 5.5", "Opus 4.8", "ER 2"], [51.1, 79.2, 81.7, 93.0])
    panel(axes[1], "人との距離の誤差 (m。小さいほど良い) ", ["ER 1.6", "GPT 5.5", "Opus 4.8", "ER 2"], [1.40, 0.53, 0.54, 0.36], fmt="{:.2f}")
    fig.suptitle("人の近くで安全に止まるための「距離の見積もり」 (青が ER 2) ", x=0.04, ha="left", fontsize=20, fontweight="bold")
    fig.text(0.04, 0.02, "出典: Gemini Robotics 2 Safety Report (2026/7/29)。1 枚の画像からの推定。", fontsize=11, color="#5f6368")
    fig.tight_layout(rect=(0, 0.06, 1, 0.9))
    fig.savefig(OUT / "chart-official-safety.png")
    plt.close(fig)
    print("saved chart-official-safety")

    # 当日の実測
    res_p = OUT / "bench-results.json"
    if not res_p.exists():
        return
    res = json.loads(res_p.read_text(encoding="utf-8"))
    label = {"gemini-robotics-er-2-preview": "ER 2", "gemini-4-hydrogen": "Gemini 4 Hydrogen", "gemini-3.8-flash": "Gemini 3.8 Flash"}
    order = ["gemini-3.8-flash", "gemini-4-hydrogen", "gemini-robotics-er-2-preview"]
    acts = res.get("act") or []
    fig, axes = plt.subplots(2, 2, figsize=(16, 9), dpi=120)
    axes = axes.flat
    pt = {m: [r["sec"] for r in res["pointing"] if r["model"] == m] for m in order}
    panel(axes[0], "画像: 正解 13 個を点で示す時間 (秒。短いほど良い) \n正解率は 3 モデルとも 100%",
          [label[m] for m in order], [sum(v) / len(v) for v in pt.values()], unit=" 秒")
    vid = {m: [r["accuracy"] for r in res["video"] if r["model"] == m] for m in order}
    panel(axes[1], "動画: 成功／失敗の判定の正解率 (%) \n成功・落下・締め忘れの 3 本 × 3 回", [label[m] for m in order],
          [sum(v) / len(v) for v in vid.values()], fmt="{:.0f}")
    if acts:
        am = [m for m in order if any(a["model"] == m for a in acts)]
        runs = max(len(a["runs"]) for a in acts)
        okr = {m: [a["ok_rate"] for a in acts if a["model"] == m] for m in am}
        panel(axes[2], f"Tool Use: 期待どおりに動いた・止まった割合 (%) \n通常・落下品・人の手・危険な指示 × {runs} 回", [label[m] for m in am],
              [sum(v) / len(v) for v in okr.values()], fmt="{:.0f}")
        sec = {m: [a["sec"] for a in acts if a["model"] == m and a["case"].startswith("通常")] for m in am}
        panel(axes[3], "Tool Use: 通常の作業 (異物除去＋補充) にかかった時間 (秒) \n約 20 回の呼び出しを含む", [label[m] for m in am],
              [v[0] for v in sec.values()], unit=" 秒", fmt="{:.0f}")
    else:
        axes[2].axis("off"); axes[3].axis("off")
    fig.suptitle(f"当日の実測 ({res['date']}・このハンズオンのサンプルで。青が ER 2) ", x=0.04, ha="left", fontsize=20, fontweight="bold")
    fig.text(0.04, 0.02, "deploy/bench.py で測定。サンプル数が少ないため参考値。thinking_level=low、location=global、Vertex AI。", fontsize=11, color="#5f6368")
    fig.tight_layout(rect=(0, 0.05, 1, 0.93), h_pad=3)
    fig.savefig(OUT / "chart-measured.png")
    plt.close(fig)
    print("saved chart-measured")


def slide_quota():
    """Quota・API 利用の注意点 (手順書と同じ 1 枚スライドの体裁)。"""
    INK, SUB = "#202124", "#5f6368"
    s = Svg()
    s.gradbar(0, 0, 1600, 8, [("0", "#ea4335"), (".33", "#fbbc04"), (".66", "#34a853"), ("1", "#4285f4")])
    s.rect(66, 56, 410, 36, "#e8f0fe", "#c6d4ee", r=18, sw=1.5)
    s.t(271, 81, "HANDS-ON", 15, 700, "#1a73e8", "middle")
    s.t(66, 162, "混雑 (429) と API 利用の注意点", 48, 800)
    s.t(66, 210, "今日は約 100 人が同じ Gemini を同時に使います。混んだときの仕組みと、お願いです。", 22, 400, SUB)

    cols = [
        ("#1a73e8", "#e8f0fe", "仕組み", "今日の API の使い方", [
            ("法人向け Gemini API (Vertex AI)", "API キー不要。ログインした権限で呼ぶ"),
            ("5 つのプロジェクトに自動で振り分け", "STEP 1 で「あなたのプロジェクト」を表示"),
            ("ER 2 の上限: 200 回/分", "1 プロジェクトあたり。約 20 人で分け合う"),
            ("agy (Gemini 4) は組織全体の共有枠", "混むと遅くなることがある"),
        ]),
        ("#188038", "#e6f4ea", "備え", "アプリに組み込み済み", [
            ("混雑 (429) は自動で再試行", "1→2→4→8→16 秒と間隔を広げて待つ"),
            ("1 つのアプリから同時 2 本まで", "1 人の連打で、みんなの枠を使い切らない"),
            ("ロボット操作はまとめて計画", "Gemini の呼び出し 22 回 → 2〜3 回"),
            ("check.py は 1 本ずつ順番に", "混雑は ✖ ではなく ⚠ (コードは直さない)"),
        ]),
        ("#e37400", "#fef7e0", "お願い", "みなさんにしてほしいこと", [
            ("⏳「混み合っています」が出たら", "1〜2 分待って、もう一度。故障ではありません"),
            ("ボタンの連打・繰り返しのループはしない", "結果が出るまで待つ (多くは 10 秒以内)"),
            ("agy に混雑を直させない", "check.py が「混雑」と言ったら、待って再実行"),
            ("社外秘の写真・動画は使わない", "今日のアプリは練習用です"),
        ]),
    ]
    X0, W, G, Y0, H = 66, 472, 26, 248, 470
    for i, (c, bg, tag, head, items) in enumerate(cols):
        x = X0 + i * (W + G)
        s.rect(x, Y0, W, H, "#ffffff", c)
        s.tab(x + 1.5, Y0 + 1.5, W - 3, 74.5, bg, 16.5)
        s.rect(x + 22, Y0 + 20, 118, 40, c, r=20)
        s.t(x + 81, Y0 + 47, tag, 20, 700, "#ffffff", "middle")
        s.t(x + 158, Y0 + 49, head, 23, 700, c)
        for j, (a, b) in enumerate(items):
            y = Y0 + 128 + j * 88
            s.circle(x + 34, y - 8, 7, c)
            s.t(x + 52, y, a, 21, 700)
            s.t(x + 52, y + 32, b, 17, 400, SUB)
    # 下の帯: 持ち帰り
    s.rect(66, 742, 1468, 96, "#f1f3f4", r=16)
    s.t(96, 799, "自社で使うときは", 21, 700, "#1a73e8")
    s.t(300, 782, "上限は「プロジェクト × モデル」ごと (Cloud コンソール ＞ IAM と管理 ＞ 割り当て)。大人数なら、プロジェクトを分けるか引き上げを申請。", 17, 400, INK)
    s.t(300, 816, "再試行は指数関数的バックオフ＋ゆらぎ (ジッター) を必ず入れる。安定した本番運用には Provisioned Throughput も検討。", 17, 400, INK)
    s.t(66, 880, "Google Cloud", 18, 500, SUB)
    s.save("quota-and-api")


TARGETS = {"step2": diag_step2, "step3": diag_step3, "loop": diag_loop, "rag": diag_rag, "safety": diag_safety,
           "sequence": diag_sequence, "charts": charts, "quota": slide_quota}

if __name__ == "__main__":
    import sys

    names = sys.argv[1:] or list(TARGETS) # 例: make-slide-assets.py step2 step3 quota (省略するとすべて)
    if bad := [n for n in names if n not in TARGETS]:
        sys.exit(f"知らない名前: {' '.join(bad)} (使えるもの: {' '.join(TARGETS)}) ")
    try:
        DECK = Deck()
    except ModuleNotFoundError:
        print("skip pptx (python-pptx がありません。pptx も作るなら uv run deploy/make-slide-assets.py) ")
    for name in names:
        TARGETS[name]()
    if DECK and DECK.prs.slides:
        DECK.save(OUT / "slides.pptx")
