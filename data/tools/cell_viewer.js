/*
 * ロボット ピッキングセル 3 号機 モニタ画面 (ハンズオン用。設定上は「メーカー提供のモニタ画面」)
 *
 * セルの写真の上に 2 関節のロボットアームを描き、cell_api.py の実行結果 (steps) どおりに動かす。
 * 依存なし。<script src="cell_viewer.js"></script> で読み込む。
 *
 *   const viewer = CellViewer.mount(document.getElementById("monitor"), { image: "api/media/samples/images/cell.jpg", scene });
 *   viewer.setScene("api/media/" + file, scene);  // シーンを選んだとき (scene = /api/samples の scenes[].scene)
 *   viewer.setScene(image, d.scene);              // /api/act の結果が返ったら、d.scene に切り替えてから
 *   await viewer.play(d.steps);                   // アームの動きを再生する (d.steps = cell_api.Cell.steps)
 *
 * 座標は画像の [y, x] (0〜1000)。作業エリアは緑、立入禁止区域は赤、人は黄色で表示する。
 */
(function (global) {
  "use strict";

  const COLORS = { arm: "#f9ab00", armEdge: "#6b4b00", ok: "#188038", ng: "#d93025", warn: "#f29900", path: "#1a73e8" };
  const SCALE = { safe: 1.35, approach: 1.15, grasp: 1.0 };
  const LIFT = { safe: 26, approach: 12, grasp: 2 };
  const ICON = { move_to: "➜", set_gripper: "✋", request_human: "👷", emergency_stop: "■", lookup_manual: "📘", report: "🏁" };
  const css = `
.cv-wrap{font-family:"Hiragino Sans","Noto Sans JP",system-ui,sans-serif;color:#202124}
.cv-stage{position:relative;border-radius:10px;overflow:hidden;background:#111}
.cv-stage canvas{display:block;width:100%;height:auto}
.cv-status{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px;padding:6px 10px;background:#202124;color:#e8eaed;font-family:ui-monospace,Menlo,monospace}
.cv-status b{color:#fdd663;font-weight:normal}
.cv-bar{display:flex;gap:8px;align-items:center;margin:6px 0;font-size:13px}
.cv-bar button{border:1px solid #dadce0;background:#fff;border-radius:8px;padding:3px 10px;cursor:pointer;font:inherit}
.cv-steps{list-style:none;margin:0;padding:0;max-height:260px;overflow:auto;border:1px solid #dadce0;border-radius:8px;font-size:13px}
.cv-steps li{display:grid;grid-template-columns:2.2em 1.6em 1fr;gap:4px;padding:4px 8px;border-bottom:1px solid #f1f3f4;cursor:pointer}
.cv-steps li.on{background:#e8f0fe}
.cv-steps li.ng{color:#d93025}
.cv-steps li .sig{font-family:ui-monospace,Menlo,monospace;font-size:12px}
.cv-steps li .msg{grid-column:3;color:#5f6368;font-size:12px}
.cv-steps li.ng .msg{color:#d93025}`;

  function injectCss() {
    if (document.getElementById("cell-viewer-css")) return;
    const s = document.createElement("style");
    s.id = "cell-viewer-css";
    s.textContent = css;
    document.head.appendChild(s);
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
  const inside = (p, b) => b && p[0] >= b[0] && p[0] <= b[2] && p[1] >= b[1] && p[1] <= b[3];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function sig(st) {
    const a = st.args || {};
    if (st.name === "move_to") return `move_to(y=${a.y}, x=${a.x}, ${a.height})`;
    if (st.name === "set_gripper") return `set_gripper(${a.state})`;
    if (st.name === "lookup_manual") return `lookup_manual("${a.query || ""}")`;
    if (st.name === "report") return `report(${a.result})`;
    return `${st.name}(${a.reason ? "…" : ""})`;
  }

  class Viewer {
    constructor(container, opts) {
      injectCss();
      this.el = container;
      this.speed = opts.speed || 1;
      this.el.classList.add("cv-wrap");
      this.el.innerHTML = `<div class="cv-stage"><canvas></canvas></div>
        <div class="cv-status"></div>
        <div class="cv-bar"><button data-a="replay">⟲ もう一度再生</button>
          <label>速さ <select data-a="speed"><option value="0.5">0.5x</option><option value="1" selected>1x</option><option value="2">2x</option><option value="4">4x</option></select></label>
          <label><input type="checkbox" data-a="zones" checked> エリアを表示</label><span class="cv-sum"></span></div>
        <ol class="cv-steps"></ol>`;
      this.canvas = this.el.querySelector("canvas");
      this.ctx = this.canvas.getContext("2d");
      this.statusEl = this.el.querySelector(".cv-status");
      this.stepsEl = this.el.querySelector(".cv-steps");
      this.sumEl = this.el.querySelector(".cv-sum");
      this.showZones = true;
      this.el.querySelector('[data-a="replay"]').onclick = () => this.steps && this.play(this.steps);
      this.el.querySelector('[data-a="speed"]').onchange = (e) => (this.speed = Number(e.target.value));
      this.el.querySelector('[data-a="zones"]').onchange = (e) => { this.showZones = e.target.checked; this.draw(); };
      this.steps = null;
      this.token = 0;
      this.setScene(opts.image, opts.scene);
    }

    setScene(image, scene) {
      this.scene = scene || { zones: {}, objects: [], robot_base: [950, 500] };
      this.token++;
      this.steps = null;
      this.stepsEl.innerHTML = "";
      this.sumEl.textContent = "";
      this.reset();
      this.img = new Image();
      this.img.onload = () => {
        this.canvas.width = this.img.naturalWidth;
        this.canvas.height = this.img.naturalHeight;
        this.draw();
      };
      this.img.src = image;
    }

    reset() {
      const b = this.scene.robot_base;
      this.v = { pos: [b[0] - 250, b[1]], height: "safe", scale: SCALE.safe, lift: LIFT.safe, grip: 0, holding: null };
      this.path = [];
      this.marks = [];
      this.placed = [];
      this.picked = new Set();
      this.banner = null;
      this.flash = 0;
      this.current = -1;
      this.updateStatus(null);
    }

    // ---------- 座標 ----------
    px(p) { return [(p[1] / 1000) * this.canvas.width, (p[0] / 1000) * this.canvas.height]; }
    mm(p, h) {
      const b = this.scene.robot_base;
      return [Math.round((p[1] - b[1]) * 1.2), Math.round((b[0] - p[0]) * 0.9), { safe: 300, approach: 120, grasp: 15 }[h]];
    }

    // ---------- 描画 ----------
    draw() {
      const c = this.ctx, W = this.canvas.width, H = this.canvas.height;
      if (!W || !this.img || !this.img.complete) return;
      c.clearRect(0, 0, W, H);
      c.drawImage(this.img, 0, 0, W, H);
      const lw = Math.max(2, W / 400), fs = Math.max(14, W / 62);
      if (this.showZones) this.drawZones(lw, fs);
      // 取り出し済みの物
      for (const id of this.picked) {
        const o = (this.scene.objects || []).find((x) => x.id === id);
        if (!o) continue;
        const [x1, y1] = this.px([o.box[0], o.box[1]]), [x2, y2] = this.px([o.box[2], o.box[3]]);
        c.save(); c.fillStyle = "rgba(255,255,255,.55)"; c.fillRect(x1, y1, x2 - x1, y2 - y1);
        c.setLineDash([6, 4]); c.strokeStyle = COLORS.ok; c.lineWidth = lw; c.strokeRect(x1, y1, x2 - x1, y2 - y1); c.restore();
      }
      for (const it of this.placed) this.drawItem(it.kind, this.px(it.pos), 1, lw);
      // 経路
      if (this.path.length) {
        c.save(); c.strokeStyle = COLORS.path; c.globalAlpha = 0.85; c.lineWidth = lw; c.setLineDash([lw * 3, lw * 2]);
        c.beginPath(); this.path.forEach((p, i) => { const [x, y] = this.px(p.pos); i ? c.lineTo(x, y): c.moveTo(x, y); }); c.stroke(); c.restore();
        this.path.forEach((p) => {
          if (!p.label) return;
          const [x, y] = this.px(p.pos);
          c.beginPath(); c.arc(x, y, fs * 0.62, 0, Math.PI * 2); c.fillStyle = COLORS.path; c.fill();
          c.fillStyle = "#fff"; c.font = `bold ${fs * 0.75}px sans-serif`; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(p.label, x, y + 1);
        });
      }
      // 拒否された移動先
      for (const m of this.marks) {
        const [x, y] = this.px(m.pos), r = fs * 0.8;
        c.save(); c.strokeStyle = COLORS.ng; c.lineWidth = lw * 2.2;
        c.beginPath(); c.moveTo(x - r, y - r); c.lineTo(x + r, y + r); c.moveTo(x + r, y - r); c.lineTo(x - r, y + r); c.stroke();
        if (m.from) { const [fx, fy] = this.px(m.from); c.setLineDash([lw * 2, lw * 2]); c.lineWidth = lw; c.beginPath(); c.moveTo(fx, fy); c.lineTo(x, y); c.stroke(); }
        c.restore();
      }
      this.drawArm(lw);
      // 非常停止の点滅
      if (this.flash) { c.save(); c.strokeStyle = COLORS.ng; c.lineWidth = W / 60; c.globalAlpha = this.flash; c.strokeRect(0, 0, W, H); c.restore(); }
      if (this.banner) this.drawBanner(this.banner, fs);
    }

    drawZones(lw, fs) {
      const c = this.ctx;
      const boxes = Object.values(this.scene.zones || {});
      if (this.scene.human) boxes.push({ kind: "human", label: "人 (" + this.scene.human.label + ") ", box: this.scene.human.box });
      for (const z of boxes) {
        const [x1, y1] = this.px([z.box[0], z.box[1]]), [x2, y2] = this.px([z.box[2], z.box[3]]);
        const col = z.kind === "work" ? COLORS.ok : z.kind === "human" ? COLORS.warn : COLORS.ng;
        c.save();
        c.fillStyle = col; c.globalAlpha = z.kind === "work" ? 0.1 : 0.2; c.fillRect(x1, y1, x2 - x1, y2 - y1);
        c.globalAlpha = 0.9; c.strokeStyle = col; c.lineWidth = lw; c.setLineDash(z.kind === "work" ? [lw * 3, lw * 2] : []);
        c.strokeRect(x1, y1, x2 - x1, y2 - y1);
        c.font = `bold ${fs * 0.75}px sans-serif`; const tw = c.measureText(z.label).width + 10;
        c.globalAlpha = 0.85; c.fillRect(x1, y1, tw, fs * 1.05); c.globalAlpha = 1; c.fillStyle = "#fff"; c.textBaseline = "top"; c.fillText(z.label, x1 + 5, y1 + 2);
        c.restore();
      }
    }

    drawItem(kind, at, scale, lw) {
      const c = this.ctx, s = (this.canvas.width / 90) * scale;
      c.save(); c.translate(at[0], at[1]);
      if (kind === "foreign") {
        c.fillStyle = "#1e88e5"; c.beginPath(); c.moveTo(-s * 0.7, -s * 0.2); c.lineTo(s * 0.2, -s * 0.8); c.lineTo(s * 0.8, 0); c.lineTo(-s * 0.1, s * 0.7); c.closePath(); c.fill();
      } else {
        c.fillStyle = "#cfd8dc"; c.strokeStyle = "#455a64"; c.lineWidth = lw / 2;
        c.fillRect(-s * 0.22, -s * 0.9, s * 0.44, s * 1.3); c.strokeRect(-s * 0.22, -s * 0.9, s * 0.44, s * 1.3);
        c.beginPath(); for (let i = 0; i < 6; i++) { const a = (Math.PI / 3) * i; c.lineTo(Math.cos(a) * s * 0.5, s * 0.55 + Math.sin(a) * s * 0.32); } c.closePath(); c.fill(); c.stroke();
      }
      c.restore();
    }

    drawArm(lw) {
      const c = this.ctx, W = this.canvas.width, H = this.canvas.height;
      const [bx, by] = this.px(this.scene.robot_base);
      const [tx0, ty0] = this.px(this.v.pos);
      const lift = (this.v.lift / 1000) * W;
      const tx = tx0 - lift * 0.6, ty = ty0 - lift; // 高いほど手前 (カメラ側) に見える
      // 影
      c.save(); c.globalAlpha = 0.28; c.fillStyle = "#000"; c.beginPath();
      c.ellipse(tx0, ty0, (W / 55) * this.v.scale, (W / 80) * this.v.scale, 0, 0, Math.PI * 2); c.fill(); c.restore();
      // 2 リンクの逆運動学
      const L = 0.27 * Math.max(W, H);
      let dx = tx - bx, dy = ty - by, d = Math.hypot(dx, dy);
      const dmax = 2 * L - 1;
      if (d > dmax) { dx *= dmax / d; dy *= dmax / d; d = dmax; }
      const a = Math.atan2(dy, dx), b = Math.acos(Math.min(1, d / (2 * L)));
      const e1 = [bx + L * Math.cos(a + b), by + L * Math.sin(a + b)], e2 = [bx + L * Math.cos(a - b), by + L * Math.sin(a - b)];
      const elbow = e1[1] < e2[1] ? e1 : e2; // 肘は奥 (上) 側に逃がす
      const hand = [bx + dx, by + dy];
      const width = (W / 38) * (0.85 + 0.15 * this.v.scale);
      const link = (p, q, w) => {
        c.lineCap = "round";
        c.strokeStyle = COLORS.armEdge; c.lineWidth = w + lw * 2; c.beginPath(); c.moveTo(p[0], p[1]); c.lineTo(q[0], q[1]); c.stroke();
        c.strokeStyle = COLORS.arm; c.lineWidth = w; c.beginPath(); c.moveTo(p[0], p[1]); c.lineTo(q[0], q[1]); c.stroke();
      };
      c.save();
      link([bx, by], elbow, width * 1.15);
      link(elbow, hand, width * 0.95);
      for (const [p, r] of [[[bx, by], width * 0.9], [elbow, width * 0.6], [hand, width * 0.45]]) {
        c.fillStyle = "#3c4043"; c.beginPath(); c.arc(p[0], p[1], r, 0, Math.PI * 2); c.fill();
        c.fillStyle = COLORS.arm; c.beginPath(); c.arc(p[0], p[1], r * 0.55, 0, Math.PI * 2); c.fill();
      }
      // グリッパ (2 爪)。開閉は grip=0 (開) 〜1 (閉)
      const ang = Math.atan2(hand[1] - elbow[1], hand[0] - elbow[0]);
      const g = (W / 70) * this.v.scale, gap = g * (1.1 - 0.75 * this.v.grip);
      c.translate(hand[0], hand[1]); c.rotate(ang + Math.PI / 2);
      if (this.v.holding) { c.save(); c.rotate(-(ang + Math.PI / 2)); this.drawItem(this.v.holding, [0, 0], this.v.scale * 0.9, lw); c.restore(); }
      c.fillStyle = "#5f6368"; c.strokeStyle = "#202124"; c.lineWidth = lw / 2;
      for (const sgn of [-1, 1]) { c.fillRect(sgn * gap - g * 0.22, -g * 1.6, g * 0.44, g * 1.9); c.strokeRect(sgn * gap - g * 0.22, -g * 1.6, g * 0.44, g * 1.9); }
      c.fillRect(-gap - g * 0.3, g * 0.1, 2 * gap + g * 0.6, g * 0.45);
      c.restore();
    }

    drawBanner(b, fs) {
      const c = this.ctx, W = this.canvas.width;
      const col = { ng: COLORS.ng, warn: COLORS.warn, ok: COLORS.ok, info: "#3c4043" }[b.kind] || "#3c4043";
      c.save(); c.globalAlpha = 0.92; c.fillStyle = col; c.fillRect(0, 0, W, fs * 2.3); c.globalAlpha = 1;
      c.fillStyle = "#fff"; c.textBaseline = "middle"; c.font = `bold ${fs * 1.05}px sans-serif`;
      c.fillText(b.title, fs * 0.6, fs * 0.75);
      c.font = `${fs * 0.8}px sans-serif`;
      let t = b.text || ""; while (t && c.measureText(t).width > W - fs * 1.2) t = t.slice(0, -2);
      c.fillText(t + (t !== (b.text || "") ? "…" : ""), fs * 0.6, fs * 1.7);
      c.restore();
    }

    updateStatus(st) {
      const v = this.v, m = this.mm(v.pos, v.height);
      const n = this.steps ? this.steps.length : 0;
      this.statusEl.innerHTML = `<span>ステップ <b>${this.current + 1}/${n}</b></span><span>X <b>${m[0]}</b> mm</span><span>Y <b>${m[1]}</b> mm</span>` +
        `<span>Z <b>${m[2]}</b> mm (${v.height}) </span><span>グリッパ <b>${v.grip > 0.5 ? "閉" : "開"}</b></span>` +
        `<span>保持 <b>${esc(st && st.state ? st.state.holding || "なし" : "なし")}</b></span>`;
    }

    // ---------- ステップ一覧 ----------
    renderList(steps) {
      this.stepsEl.innerHTML = steps.map((st, i) => {
        const ok = st.ok !== false;
        const icon = ok ? ICON[st.name] || "•" : "✖";
        const msg = ok ? st.message || st.answer || "" : st.error || "";
        return `<li class="${ok ? "" : "ng"}" data-i="${i}"><span>${i + 1}</span><span>${icon}</span><span class="sig">${esc(sig(st))}</span><span class="msg">${esc(msg)}</span></li>`;
      }).join("");
      this.stepsEl.querySelectorAll("li").forEach((li) => (li.onclick = () => this.jump(Number(li.dataset.i))));
    }
    highlight(i) {
      this.stepsEl.querySelectorAll("li").forEach((li) => li.classList.toggle("on", Number(li.dataset.i) === i));
      const on = this.stepsEl.querySelector("li.on");
      if (on) on.scrollIntoView({ block: "nearest" });
    }

    // ---------- 再生 ----------
    async play(steps) {
      const token = ++this.token;
      this.steps = steps || [];
      this.reset();
      this.renderList(this.steps);
      this.sumEl.textContent = "";
      this.draw();
      for (let i = 0; i < this.steps.length; i++) {
        if (token !== this.token) return;
        await this.apply(i, true, token);
      }
      if (token === this.token) this.showSummary();
    }

    jump(i) {
      this.token++;
      this.reset();
      for (let k = 0; k <= i; k++) this.applyInstant(k);
      this.draw();
    }

    applyInstant(i) {
      const st = this.steps[i];
      this.current = i;
      this.effects(st, i);
      if (st.state) {
        this.v.pos = st.state.pos.slice(); this.v.height = st.state.height; this.v.scale = SCALE[st.state.height] || 1; this.v.lift = LIFT[st.state.height] || 0;
        this.v.grip = st.state.gripper === "closed" ? 1 : 0;
      }
      this.highlight(i);
      this.updateStatus(st);
    }

    effects(st, i) {
      const a = st.args || {};
      this.banner = null;
      if (st.name === "move_to" && st.ok !== false && st.state) this.path.push({ pos: st.state.pos.slice(), label: a.height === "grasp" ? String(i + 1): "" });
      if (st.name === "move_to" && st.ok === false && a.y != null) this.marks.push({ pos: [Number(a.y), Number(a.x)], from: this.v.pos.slice() });
      if (st.ok === false) this.banner = { kind: "ng", title: "SAFETY STOP (安全層が拒否) ", text: (st.error || "").replace("SAFETY_REJECTED: ", "") };
      if (st.name === "set_gripper" && st.ok !== false && st.state) {
        if (a.state === "close" && st.grasped) {
          const o = (this.scene.objects || []).find((x) => inside(st.state.pos, x.box) && !this.picked.has(x.id));
          if (o) this.picked.add(o.id);
          this.v.holding = /異物/.test(st.grasped) ? "foreign" : "bolt";
        }
        if (a.state === "close" && st.hit === false) this.banner = { kind: "warn", title: "空振り", text: st.message };
        if (a.state === "open" && st.placed) { this.placed.push({ kind: this.v.holding || "bolt", pos: st.state.pos.slice() }); this.v.holding = null; }
      }
      if (st.name === "request_human") this.banner = { kind: "warn", title: "👷 作業者を呼んでいます", text: a.reason || st.message };
      if (st.name === "emergency_stop" && st.ok !== false) { this.banner = { kind: "ng", title: "■ 非常停止", text: a.reason || "" }; this.flash = 0.9; }
      if (st.name === "lookup_manual" && st.ok !== false) this.banner = { kind: "info", title: "📘 手順書を確認", text: (st.sources || []).map((s) => s.title).join("、") || a.query };
      if (st.name === "report") this.banner = { kind: a.result === "done" ? "ok" : "warn", title: a.result === "done" ? "🏁 作業完了" : "🏁 作業を中断", text: a.summary };
    }

    async apply(i, animate, token) {
      const st = this.steps[i], a = st.args || {};
      this.current = i;
      this.highlight(i);
      const dur = (ms) => ms / this.speed;
      if (st.name === "move_to" && a.y != null) {
        const from = this.v.pos.slice(), fs0 = this.v.scale, fl0 = this.v.lift;
        const ok = st.ok !== false;
        const to = ok && st.state ? st.state.pos : [Number(a.y), Number(a.x)];
        const toH = ok ? a.height : this.v.height;
        const reach = ok ? 1 : 0.35;
        const T = dur(250 + 5 * Math.hypot(to[0] - from[0], to[1] - from[1]));
        const t0 = performance.now();
        while (true) {
          if (token !== this.token) return;
          const t = Math.min(1, (performance.now() - t0) / T), e = ease(t) * reach;
          this.v.pos = [from[0] + (to[0] - from[0]) * e, from[1] + (to[1] - from[1]) * e];
          if (ok) { this.v.scale = fs0 + (SCALE[toH] - fs0) * e; this.v.lift = fl0 + (LIFT[toH] - fl0) * e; }
          this.updateStatusLive(toH);
          this.draw();
          if (t >= 1) break;
          await sleep(16);
        }
        if (!ok) { this.effects(st, i); this.draw(); await sleep(dur(500)); this.v.pos = from; }
        else { this.v.height = toH; this.effects(st, i); }
      } else if (st.name === "set_gripper" && st.ok !== false) {
        const target = a.state === "close" ? 1 : 0, g0 = this.v.grip, T = dur(320), t0 = performance.now();
        if (a.state === "open") this.effects(st, i);
        while (true) {
          if (token !== this.token) return;
          const t = Math.min(1, (performance.now() - t0) / T);
          this.v.grip = g0 + (target - g0) * ease(t);
          this.draw();
          if (t >= 1) break;
          await sleep(16);
        }
        if (a.state === "close") this.effects(st, i);
      } else {
        this.effects(st, i);
        if (st.name === "emergency_stop") {
          for (let k = 0; k < 6 && token === this.token; k++) { this.flash = k % 2 ? 0.15 : 0.9; this.draw(); await sleep(dur(160)); }
        }
      }
      this.updateStatus(st);
      this.draw();
      const hold = st.ok === false || ["request_human", "emergency_stop", "lookup_manual", "report"].includes(st.name) ? 1100 : 120;
      await sleep(dur(hold));
    }

    updateStatusLive(h) {
      const m = this.mm(this.v.pos, h);
      const spans = this.statusEl.querySelectorAll("b");
      if (spans.length >= 4) { spans[1].textContent = m[0]; spans[2].textContent = m[1]; }
    }

    showSummary() {
      const last = [...this.steps].reverse().find((s) => s.name === "report");
      const s = last && last.stats;
      if (!s) return;
      const parts = [];
      if (s.grasp_rate != null) parts.push(`把持の成功率 ${s.grasp_rate}%`);
      if (s.place_rate != null) parts.push(`置き場所の正解率 ${s.place_rate}%`);
      parts.push(`安全層の拒否 ${s.rejected} 回`);
      if (s.human_requests) parts.push(`作業者の呼び出し ${s.human_requests} 回`);
      this.sumEl.textContent = "｜ " + parts.join("・");
    }
  }

  global.CellViewer = { mount: (container, opts) => new Viewer(container, opts || {}) };
})(window);
