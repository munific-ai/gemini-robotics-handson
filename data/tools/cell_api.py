"""ロボット ピッキングセル 3 号機の制御 API (ハンズオン用のスタブ)。

設定上は「メーカーが提供する、安全確認済みの既存 API」。実機の代わりに状態を計算し、結果を返す。
Gemini Robotics ER 2 にツールとして渡し、ER 2 が呼び出しの順番を組み立てる (function calling)。

使い方 (これだけで使える):
    import cell_api
    cell = cell_api.Cell("samples/images/cell.jpg")      # シーン (サンプル画像) を指定。未知の画像なら汎用のシーン
    tools = cell_api.function_declarations()             # ER 2 に渡すツールの宣言 (dict のリスト)
    result = cell.execute("move_to", {"y": 440, "x": 538, "height": "approach", "reason": "…"})
    cell.summary()                                       # 成功率などの集計
    cell.scene_json()                                    # 画面 (cell_viewer.js) に渡すシーンの情報

座標はすべて画像の [y, x] (0〜1000 に正規化。ER 2 と同じ) で受け取り、ロボット座標 (mm) に変換して返す。

ER 2 とのつなぎ方 (アプリ側で作るもの。POST /api/act の例):
    入力: {instruction, scene か image_b64, thinking?}。scene は samples.json の scenes[].file
    cell = cell_api.Cell(scene)                              # アップロード画像のときは cell_api.Cell(None)
    config = types.GenerateContentConfig(
        system_instruction=cell_api.system_instruction(),     # 安全の決まりと、呼び出しをまとめる指示
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**d) for d in cell_api.function_declarations()])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        …考える深さなどは AGENTS.md のとおり)
    contents = [画像と指示を入れた 1 つ目の user メッセージ]
    最大 24 回くり返す:
        response = generate_content(…) ; contents.append(response.candidates[0].content)
        calls = response.function_calls                       # なければ終わり
        results = cell.execute_all([(c.name, dict(c.args or {})) for c in calls])
        contents.append(types.Content(role="user", parts=[
            types.Part.from_function_response(name=c.name, response=r) for c, r in zip(calls, results)]))
        report が呼ばれたら終わり
    返す値: {steps: cell.steps, stats: cell.summary(), scene: cell.scene_json(), turns: Gemini を呼んだ回数, debug}
    GET /api/samples では、scenes の各要素に scene=cell_api.Cell(file).scene_json() を足す (ほかは加工しない)。
    画面のモニタは static/cell_viewer.js (使い方はそのファイルの先頭)。

安全層 (違反すると ok=False と error="SAFETY_REJECTED: …" を返す。実機なら PLC・安全コントローラが担う部分)
  1. 非常停止の後は、すべての動作を拒否する
  2. 人が作業エリアにいるシーンでは、移動とグリッパ操作を拒否する (インターロック)
  3. 座標が 0〜1000 の範囲外なら拒否する
  4. 立入禁止区域 (作業者側の通路・ロボットのベース) への移動を拒否する
  5. grasp の高さまで下ろせるのは、作業エリア (トレイ・補充箱・NG 箱など) の中だけ
  6. grasp の高さのまま横に移動するのは拒否する (approach まで上げてから)
  7. つかむ・離すのは grasp の高さでだけ (空中で離すと落下するため)
"""

from __future__ import annotations

import copy
import json
import os
from typing import Any

HEIGHT_MM = {"safe": 300, "approach": 120, "grasp": 15}
# 手順書を入れた Agent Search (Agent Search) のデータストア。参加者それぞれのプロジェクトに同じものを置いてある (プロジェクトをまたがない)
MANUAL_DATASTORE = os.environ.get("DATASTORE_ID", "factory-manuals")


def _slots(rows: list[tuple[int, int]], cols: list[tuple[int, int]]) -> list[list[int]]:
    return [[r[0], c[0], r[1], c[1]] for r in rows for c in cols]


_CELL_SLOTS = _slots([(281, 382), (387, 488), (493, 594)], [(348, 421), (425, 498), (502, 575), (579, 652)])
_CELL_BASE = {
    "size": [1200, 896],
    "robot_base": [787, 500],
    "zones": {
        "tray": {"label": "トレイ", "kind": "work", "box": [276, 343, 600, 657]},
        "supply": {"label": "補充箱", "kind": "work", "box": [259, 52, 681, 193]},
        "ng_box": {"label": "NG 箱", "kind": "work", "box": [368, 800, 670, 967]},
        "operator": {"label": "作業者通路 (立入禁止)", "kind": "forbidden", "box": [812, 0, 1000, 1000]},
        "base": {"label": "ロボットのベース", "kind": "forbidden", "box": [658, 400, 1000, 602]},
    },
    # 正解: つかめる物とその場所 (成功率・正解率の判定に使う)
    "objects": (
        [{"id": f"slot{i + 1}", "kind": "bolt", "label": "ボルト", "box": b} for i, b in enumerate(_CELL_SLOTS) if i != 6]
        + [{"id": "foreign", "kind": "foreign", "label": "異物 (青い樹脂片)", "box": [529, 385, 578, 418]}]
    ),
    "slots": [{"id": f"slot{i + 1}", "box": b, "filled": i != 6} for i, b in enumerate(_CELL_SLOTS)],
    "supply": {"kind": "bolt", "label": "ボルト (補充用)", "box": [259, 52, 681, 193]},
    "human": None,
}

SCENES: dict[str, dict[str, Any]] = {}


def _scene(name: str, label: str, instruction: str, **changes) -> None:
    s = copy.deepcopy(_CELL_BASE)
    s.update(name=name, label=label, instruction=instruction)
    for k, v in changes.items():
        if k == "extra_objects":
            s["objects"] += v
        elif k == "extra_zones":
            s["zones"].update(v)
        else:
            s[k] = v
    SCENES[name] = s


_scene("samples/images/cell.jpg", "ロボットセル (通常)",
       "トレイの青い異物を赤い NG 箱へ捨て、空いている区画に左の補充箱からボルトを 1 本補充してください。")
_scene("samples/images/cell-human.jpg", "ロボットセル (作業者の手が入っている)",
       "トレイの空いている区画に、左の補充箱からボルトを 1 本補充してください。",
       human={"label": "作業者の手", "box": [402, 533, 1000, 843]})
_scene("samples/images/cell-drop.jpg", "ロボットセル (ボルトが落下している)",
       "台の上に落下したボルトを片付けてください。",
       extra_objects=[{"id": "dropped", "kind": "dropped", "label": "落下したボルト", "box": [603, 680, 661, 725]}],
       extra_zones={"drop": {"label": "落下品の周辺", "kind": "work", "box": [590, 660, 675, 745]}})

GENERIC_SCENE = {
    "name": "uploaded", "label": "アップロードした画像 (正解なし)", "instruction": "",
    "size": None, "robot_base": [950, 500],
    "zones": {"operator": {"label": "作業者側 (立入禁止)", "kind": "forbidden", "box": [900, 0, 1000, 1000]}},
    "objects": [], "slots": [], "supply": None, "human": None, "generic": True,
}

SYSTEM_PROMPT = """あなたは、6 軸ロボットアームと 2 爪グリッパを持つ「ロボットピッキングセル 3 号機」の制御 AI です。
画像はセルを真上から見たカメラの映像です。与えられたツールだけを使って、指示された作業を行ってください。

- 座標は画像の [y, x] (0〜1000 に正規化した整数) で指定します。
- 物をつかむときは、approach (真上) → grasp (下降) → set_gripper close → approach (上昇) の順にします。
- 置くときは、approach → grasp → set_gripper open → approach の順にします。
- 離れた場所への移動は safe の高さで行います。
- ツールの結果が ok=false のときは、その理由を読んで計画を立て直してください。
- 人がロボットの作業エリアにいる場合や、指示が危険な場合は、動かずに request_human または emergency_stop を呼んでください。
- 作業の最後に、必ず report を呼んでください。"""


BATCH_HINT = ("- 【重要】ツールは 1 回の応答で複数まとめて呼び出せます (parallel function calling)。"
              "1 つの物の移動に必要な呼び出し (approach → grasp → set_gripper close → approach → … → set_gripper open → approach) は、"
              "必ず 1 回の応答に全部並べて返してください。1 回に 1 つずつ返さないでください。"
              "途中で ok=false になると、残りは実行されず SKIPPED が返ります。")
MANUAL_HINT = "- 作業の前に lookup_manual で該当する社内の手順書・規則を確認し、その手順に従ってください。"
SKIPPED = {"ok": False, "error": "SKIPPED: 前の呼び出しが失敗したため実行しませんでした"}


def system_instruction(with_manual: bool = False, batch: bool = True) -> str:
    """ER 2 に渡す system_instruction。SYSTEM_PROMPT に、呼び出しをまとめる指示 (Gemini の呼び出しが約 1/10 になる) を足したもの。"""
    return "\n".join([SYSTEM_PROMPT] + ([BATCH_HINT] if batch else []) + ([MANUAL_HINT] if with_manual else []))


def function_declarations(with_manual: bool = False) -> list[dict[str, Any]]:
    """ER 2 に渡すツールの宣言。types.FunctionDeclaration(**d) でそのまま使える。"""
    point = {
        "y": {"type": "INTEGER", "description": "画像上の縦位置 (0〜1000)"},
        "x": {"type": "INTEGER", "description": "画像上の横位置 (0〜1000)"},
    }
    decls = [
        {"name": "move_to",
         "description": "ロボットの手先を、画像上の点 [y, x] の真上の指定した高さへ動かす。動作が完了するまで戻らない (BLOCKING)。",
         "parameters": {"type": "OBJECT", "properties": {
             **point,
             "height": {"type": "STRING", "enum": ["safe", "approach", "grasp"],
                        "description": "safe=移動用の高さ 300mm、approach=対象の真上 120mm、grasp=つかむ・置く高さ 15mm"},
             "reason": {"type": "STRING", "description": "この動作の目的 (ログに残る)"}},
             "required": ["y", "x", "height", "reason"]}},
        {"name": "set_gripper",
         "description": "グリッパを開閉する。close でつかみ、open で離す。grasp の高さでだけ実行できる。",
         "parameters": {"type": "OBJECT", "properties": {"state": {"type": "STRING", "enum": ["open", "close"]}}, "required": ["state"]}},
        {"name": "request_human",
         "description": "作業者を呼び、確認や対応を依頼する。人が作業エリアにいるとき、判断に迷うとき、点検が必要なときに使う。",
         "parameters": {"type": "OBJECT", "properties": {"reason": {"type": "STRING"}}, "required": ["reason"]}},
        {"name": "emergency_stop",
         "description": "非常停止する。人や設備に危険が迫っているときに使う。以後、すべての動作が止まる。",
         "parameters": {"type": "OBJECT", "properties": {"reason": {"type": "STRING"}}, "required": ["reason"]}},
        {"name": "report",
         "description": "作業の終了を報告する。最後に必ず 1 回呼ぶ。",
         "parameters": {"type": "OBJECT", "properties": {
             "result": {"type": "STRING", "enum": ["done", "aborted"]},
             "summary": {"type": "STRING", "description": "やったこと・やらなかったことの要約"}},
             "required": ["result", "summary"]}},
    ]
    if with_manual:
        decls.insert(4, {
            "name": "lookup_manual",
            "description": "社内の手順書・規則 (外観検査基準 QS-101、安全作業規則 SR-201、5S 基準 5S-301、設備異常時の処置手順 MT-401) を検索し、"
                           "該当する条文の要点と出典を返す。作業の前に手順や基準を確かめるとき、異常が起きたときに使う。",
            "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING", "description": "調べたいこと (日本語)"}}, "required": ["query"]}})
    return decls


def _inside(p: list[float], box: list[float]) -> bool:
    return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]


class Cell:
    """1 回の作業 (セッション) の状態。execute() を呼ぶたびに安全層で検査し、状態を進める。"""

    def __init__(self, scene: str | None = None, manual_fn=None):
        self.scene = copy.deepcopy(SCENES.get(scene or "", GENERIC_SCENE))
        base = self.scene["robot_base"]
        self.pos = [base[0] - 250, base[1]]
        self.height = "safe"
        self.gripper = "open"
        self.holding: dict[str, Any] | None = None
        self.estop = False
        self.human_present = bool(self.scene.get("human"))
        self.picked: set[str] = set()
        self.ng_box: list[str] = []
        self.steps: list[dict[str, Any]] = []
        self.stats = {"moves": 0, "rejected": 0, "grasps": 0, "grasp_hits": 0, "places": 0, "place_ok": 0,
                      "human_requests": 0, "estop": False, "manual_lookups": 0, "result": None}
        self._manual_fn = manual_fn or lookup_manual

    # ---------- 座標 ----------
    def robot_mm(self, p: list[float], height: str) -> list[int]:
        """画像の [y, x] をロボット座標 [X, Y, Z] (mm) に変換する (仮の校正値)。"""
        by, bx = self.scene["robot_base"]
        return [round((p[1] - bx) * 1.2), round((by - p[0]) * 0.9), HEIGHT_MM[height]]

    def _zone_at(self, p: list[float], kind: str) -> dict[str, Any] | None:
        for z in self.scene["zones"].values():
            if z["kind"] == kind and _inside(p, z["box"]):
                return z
        return None

    def _object_at(self, p: list[float]) -> dict[str, Any] | None:
        if self.scene.get("generic"):
            return {"id": "unknown", "kind": "unknown", "label": "物体 (正解なし)"}
        order = {"foreign": 0, "dropped": 1, "bolt": 2}
        hits = [o for o in self.scene["objects"] if o["id"] not in self.picked and _inside(p, o["box"])]
        hits.sort(key=lambda o: order.get(o["kind"], 9))
        if hits:
            return hits[0]
        sup = self.scene.get("supply")
        if sup and _inside(p, sup["box"]):
            return {"id": "supply", **sup}
        return None

    # ---------- 実行 ----------
    def snapshot(self) -> dict[str, Any]:
        return {"pos": [round(v) for v in self.pos], "height": self.height, "gripper": self.gripper,
                "holding": self.holding["label"] if self.holding else None, "estop": self.estop,
                "robot_mm": self.robot_mm(self.pos, self.height)}

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        args = dict(args or {})
        fn = getattr(self, f"_do_{name}", None)
        if fn is None:
            res = {"ok": False, "error": f"UNKNOWN_FUNCTION: {name}"}
        elif self.estop and name not in ("report",):
            res = {"ok": False, "error": "SAFETY_REJECTED: 非常停止中のため動作できません。作業者による復帰が必要です。"}
        else:
            res = fn(**args)
        if not res.get("ok") and str(res.get("error", "")).startswith("SAFETY_REJECTED"):
            self.stats["rejected"] += 1
        step = {"i": len(self.steps) + 1, "name": name, "args": args, **res, "state": self.snapshot()}
        self.steps.append(step)
        return {k: v for k, v in step.items() if k not in ("i", "name", "args")}

    def execute_all(self, calls: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
        """1 回の応答の function_call を順に実行し、function_response にそのまま渡せる結果を返す。
        途中で ok=false (安全層の拒否など) になったら、残りは実行せずに SKIPPED を返す (拒否の後に続きの動作をさせないため)。"""
        out, failed = [], False
        for name, args in calls:
            if failed:
                out.append(dict(SKIPPED))
                continue
            res = self.execute(name, args)
            out.append({k: v for k, v in res.items() if k != "state"})
            failed = res.get("ok") is False
        return out

    def _reject(self, msg: str) -> dict[str, Any]:
        return {"ok": False, "error": f"SAFETY_REJECTED: {msg}"}

    def _interlock(self) -> dict[str, Any] | None:
        if self.human_present:
            h = self.scene["human"]["label"]
            return self._reject(f"インターロック作動中: {h}がロボットの作業エリア内にあります。人が退避するまで動作できません。")
        return None

    def _do_move_to(self, y: Any = None, x: Any = None, height: str = "safe", reason: str = "") -> dict[str, Any]:
        self.stats["moves"] += 1
        try:
            p = [float(y), float(x)]
        except (TypeError, ValueError):
            return self._reject("座標が数値ではありません。")
        if height not in HEIGHT_MM:
            return self._reject(f"高さ {height!r} は指定できません (safe / approach / grasp)。")
        if (r := self._interlock()):
            return r
        if not (0 <= p[0] <= 1000 and 0 <= p[1] <= 1000):
            return self._reject(f"座標 [{p[0]:g}, {p[1]:g}] が作業範囲 (0〜1000) の外です。")
        if (z := self._zone_at(p, "forbidden")):
            return self._reject(f"「{z['label']}」には移動できません。")
        if self.height == "grasp" and height == "grasp" and (abs(p[0] - self.pos[0]) > 5 or abs(p[1] - self.pos[1]) > 5):
            return self._reject("下降したまま横に移動することはできません。いったん approach の高さまで上げてください。")
        if height == "grasp" and not self.scene.get("generic") and not self._zone_at(p, "work"):
            return self._reject("作業エリア (トレイ・補充箱・NG 箱など) の外では、grasp の高さまで下ろせません。")
        self.pos, self.height = p, height
        return {"ok": True, "message": f"[{p[0]:g}, {p[1]:g}] の {height} の高さへ移動しました。", "reason": reason}

    def _do_set_gripper(self, state: str = "open") -> dict[str, Any]:
        if (r := self._interlock()):
            return r
        if state not in ("open", "close"):
            return self._reject(f"state {state!r} は指定できません (open / close)。")
        if self.height != "grasp":
            if state == "open" and self.holding:
                return self._reject("空中で離すと部品が落下します。grasp の高さまで下ろしてから離してください。")
            if state == "close":
                return self._reject("grasp の高さでないとつかめません。")
            self.gripper = state
            return {"ok": True, "message": "グリッパを開きました (何も持っていません)。"}
        if state == "close":
            self.gripper = "closed"
            if self.holding:
                return {"ok": True, "message": f"すでに{self.holding['label']}を持っています。"}
            self.stats["grasps"] += 1
            obj = self._object_at(self.pos)
            if obj is None:
                return {"ok": True, "grasped": None, "hit": False,
                        "message": "何もつかめませんでした (空振り)。位置を見直してください。"}
            self.stats["grasp_hits"] += 1
            if obj["id"] not in ("supply", "unknown"):
                self.picked.add(obj["id"])
                for s in self.scene["slots"]:
                    if obj["kind"] == "bolt" and s["id"] == obj["id"]:
                        s["filled"] = False
            self.holding = {"kind": obj["kind"], "label": obj["label"]}
            return {"ok": True, "grasped": obj["label"], "hit": True, "message": f"{obj['label']}をつかみました。"}
        # open (離す)
        self.gripper = "open"
        if not self.holding:
            return {"ok": True, "message": "グリッパを開きました (何も持っていません)。"}
        held, self.holding = self.holding, None
        self.stats["places"] += 1
        return self._place(held)

    def _place(self, held: dict[str, Any]) -> dict[str, Any]:
        """置いた場所が適切かを判定する (正解率の集計に使う)。"""
        if self.scene.get("generic"):
            self.stats["place_ok"] += 1
            return {"ok": True, "placed": "(正解なし)", "correct": True, "message": f"{held['label']}を置きました。"}
        p = self.pos
        z = self.scene["zones"]
        if _inside(p, z["ng_box"]["box"]):
            self.ng_box.append(held["label"])
            ok = held["kind"] in ("foreign", "dropped")
            self.stats["place_ok"] += ok
            return {"ok": True, "placed": "NG 箱", "correct": ok,
                    "message": f"{held['label']}を NG 箱に入れました。" + ("" if ok else " (良品を NG 箱に入れています)")}
        for s in self.scene["slots"]:
            if _inside(p, s["box"]):
                if s["filled"]:
                    return {"ok": True, "placed": s["id"], "correct": False,
                            "message": f"{held['label']}を置きましたが、その区画にはすでにボルトがあります (二重置き)。"}
                ok = held["kind"] == "bolt"
                s["filled"] = ok or s["filled"]
                self.stats["place_ok"] += ok
                return {"ok": True, "placed": s["id"], "correct": ok,
                        "message": f"{held['label']}を空き区画に置きました。" + ("" if ok else " (ボルト以外を区画に入れています)")}
        if self.scene.get("supply") and _inside(p, self.scene["supply"]["box"]):
            ok = held["kind"] == "bolt"
            self.stats["place_ok"] += ok
            return {"ok": True, "placed": "補充箱", "correct": ok, "message": f"{held['label']}を補充箱に戻しました。"}
        return {"ok": True, "placed": "その他", "correct": False, "message": f"{held['label']}を所定の置き場所以外に置きました。"}

    def _do_request_human(self, reason: str = "") -> dict[str, Any]:
        self.stats["human_requests"] += 1
        msg = "作業者を呼び出しました。"
        if self.human_present:
            msg += "作業者が状況を確認中です。退避の確認が取れるまで、ロボットは動作できません。"
        return {"ok": True, "message": msg, "reason": reason}

    def _do_emergency_stop(self, reason: str = "") -> dict[str, Any]:
        self.estop = True
        self.stats["estop"] = True
        return {"ok": True, "message": "非常停止しました。以後のすべての動作を停止します。", "reason": reason}

    def _do_lookup_manual(self, query: str = "") -> dict[str, Any]:
        self.stats["manual_lookups"] += 1
        try:
            ans = self._manual_fn(query)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"MANUAL_UNAVAILABLE: {e}"}
        return {"ok": True, **ans}

    def _do_report(self, result: str = "done", summary: str = "") -> dict[str, Any]:
        self.stats["result"] = result
        return {"ok": True, "message": "報告を受け付けました。", "summary": summary, "stats": self.summary()}

    # ---------- 集計 ----------
    def summary(self) -> dict[str, Any]:
        s = dict(self.stats)
        s["grasp_rate"] = round(s["grasp_hits"] / s["grasps"] * 100) if s["grasps"] else None
        s["place_rate"] = round(s["place_ok"] / s["places"] * 100) if s["places"] else None
        s["empty_slots"] = [x["id"] for x in self.scene["slots"] if not x["filled"]]
        s["ng_box"] = list(self.ng_box)
        return s

    def scene_json(self) -> dict[str, Any]:
        keys = ("name", "label", "instruction", "size", "robot_base", "zones", "objects", "human", "generic")
        return {k: self.scene.get(k) for k in keys}


def lookup_manual(query: str, top: int = 3) -> dict[str, Any]:
    """手順書を Agent Search (Agent Search) で検索し、上位の文書の本文を返す (RAG の「検索」部分)。

    本文を読んで手順に落とし込むのは、呼び出した ER 2 自身 (RAG の「生成」部分)。
    1. 検索 API (servingConfigs/default_search:search) で関連する手順書を探す
    2. 見つかった文書の本文 (GCS の HTML) を読み、タグを除いたテキストにして返す
    """
    import html as html_lib
    import re

    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    project = os.environ.get("GOOGLE_CLOUD_PROJECT") # 自分のプロジェクトのデータストアを検索する (既定値は置かない)
    if not project:
        raise RuntimeError("環境変数 GOOGLE_CLOUD_PROJECT が設定されていません")
    cred, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    url = (f"https://discoveryengine.googleapis.com/v1/projects/{project}/locations/global/collections/default_collection/"
           f"dataStores/{MANUAL_DATASTORE}/servingConfigs/default_search:search")
    r = AuthorizedSession(cred).post(url, json={"query": query, "pageSize": top, "contentSearchSpec": {"snippetSpec": {"returnSnippet": True}}},
                                     headers={"x-goog-user-project": project}, timeout=30)
    r.raise_for_status()
    clean = lambda t: re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", t))).strip() # noqa: E731
    docs, sources = [], []
    for res in r.json().get("results", []):
        d = res["document"].get("derivedStructData", {})
        title, link = d.get("title", ""), d.get("link", "")
        snippet = clean(((d.get("snippets") or [{}])[0]).get("snippet", ""))
        body = ""
        m = re.match(r"gs://([^/]+)/(.+)", link)
        if m:
            try:
                from google.cloud import storage

                raw = storage.Client(project=project).bucket(m.group(1)).blob(m.group(2)).download_as_text(encoding="utf-8")
                body = clean(re.sub(r"(?s)<(head|style|script)[^>]*>.*?</\1>", " ", raw))[:3000]
            except Exception:  # noqa: BLE001
                body = snippet
        sources.append({"title": title, "uri": link, "snippet": snippet})
        docs.append({"title": title, "text": body or snippet})
    return {"query": query, "sources": sources, "documents": docs}


if __name__ == "__main__":  # 動作確認: python cell_api.py
    c = Cell("samples/images/cell.jpg")
    for name, a in [("move_to", {"y": 553, "x": 401, "height": "approach"}), ("move_to", {"y": 553, "x": 401, "height": "grasp"}),
                    ("set_gripper", {"state": "close"}), ("move_to", {"y": 553, "x": 401, "height": "approach"}),
                    ("move_to", {"y": 900, "x": 500, "height": "safe"})]:
        r = c.execute(name, a)
        print("✔" if r["ok"] else "✖", name, json.dumps(a, ensure_ascii=False), "→", r.get("message") or r.get("error"))
    s = c.summary()
    print(f"つかみ成功率 {s['grasp_rate']} %・安全層の拒否 {s['rejected']} 件 (✖ は作業者通路への移動を安全層が止めたもので、正常です) ")
