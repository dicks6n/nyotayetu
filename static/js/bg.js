/* ==========================================================================
   Nyota Yetu — full-page animated background (decorative only)
   Zambian-flag take on a "live engine" backdrop:
     · flowing aurora ribbons (azure / emerald / gold / copper / crimson — Tanzania, Zambia, Kenya blended)
     · betting props drifting past: Aviator planes, footballs, chips, cards, real multipliers
     · data rain of live scores & odds from the site's own feeds
     · a constellation (nyota — stars) of nodes with red/green signals firing through it
     · scan line + HUD readout
   Runs at ~30 fps, pauses when the tab is hidden, respects reduced motion.
   ========================================================================== */
(function () {
    "use strict";
    const cv = document.getElementById("ny-bg");
    if (!cv) return;
    const ctx = cv.getContext("2d");
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const C = { black: "0,0,0", white: "255,255,255", red: "226,35,59", redHi: "240,70,90", green: "25,163,91", greenHi: "60,210,120", orange: "242,140,40", azure: "30,180,230", gold: "255,210,63" };
    const rgba = (c, a) => `rgba(${c},${a})`;

    let W = 0, H = 0, dpr = 1, small = false;
    let nodes = [], edges = [], pulses = [], rings = [], rain = [], bars = [], tokens = [], last = 0;
    const mouse = { x: -9999, y: -9999 };
    const t0 = performance.now();

    // ---------------------------------------------------------------- layout
    function resize() {
        dpr = Math.min(window.devicePixelRatio || 1, 1.5);
        W = window.innerWidth; H = window.innerHeight; small = W < 700;
        cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
        cv.style.width = W + "px"; cv.style.height = H + "px";
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        build();
    }
    function build() {
        nodes = []; edges = []; pulses = []; rings = [];
        const layers = small ? 4 : 6, per = small ? 4 : 6;
        for (let l = 0; l < layers; l++) {
            for (let k = 0; k < per; k++) {
                const x = W * (0.08 + 0.84 * l / (layers - 1)) + (Math.random() - 0.5) * 40;
                const y = H * (0.12 + 0.6 * (k + 0.5) / per) + (Math.random() - 0.5) * 30;
                nodes.push({ x, y, bx: x, by: y, l, ph: Math.random() * 6.28, act: 0, star: Math.random() < 0.25 });
            }
        }
        nodes.forEach((a, i) => nodes.forEach((b, j) => {
            if (b.l === a.l + 1 && Math.random() < (small ? 0.45 : 0.36)) edges.push([i, j]);
        }));
        rain = [];
        const cols = Math.floor(W / (small ? 72 : 56));
        for (let c = 0; c < cols; c++) {
            rain.push({ x: c * (W / cols) + 8, y: Math.random() * H, v: 26 + Math.random() * 55, txt: token(), a: 0.25 + Math.random() * 0.5 });
        }
    }

    // ---------------------------------------------------------------- real data → tokens & bars
    const SAMPLE_ODDS = () => (1 + Math.random() * (Math.random() < 0.8 ? 3 : 12)).toFixed(2);
    function token() {
        if (tokens.length && Math.random() < 0.6) return tokens[Math.floor(Math.random() * tokens.length)];
        const kinds = [() => SAMPLE_ODDS(), () => SAMPLE_ODDS() + "x", () => "OV2.5 " + SAMPLE_ODDS(), () => "GG " + SAMPLE_ODDS(), () => "1X2"];
        return kinds[Math.floor(Math.random() * kinds.length)]();
    }
    const short = (name) => name.replace(/[^A-Za-z ]/g, "").split(" ").filter(Boolean).map((w) => w.slice(0, 3)).join("").slice(0, 3).toUpperCase();
    let liveCount = 0, liveNames = [];
    async function feed() {
        try {
            const t = await fetch("/sports/api/ticker/", { headers: { Accept: "application/json" } }).then((r) => r.json());
            liveCount = t.live.length;
            liveNames = t.live.map((m) => `${m.home} v ${m.away}`);
            const live = t.live.map((m) => `${short(m.home)} ${m.score[0] ?? 0}-${m.score[1] ?? 0} ${short(m.away)} ${m.period === "HT" ? "HT" : m.minute + "'"}`);
            tokens = live.concat(tokens.filter((x) => x.endsWith("x")).slice(0, 20));
        } catch (e) { /* offline is fine */ }
        try {
            const a = await fetch("/aviator/api/state/", { headers: { Accept: "application/json" } }).then((r) => r.json());
            const hist = (a.history || []).map((h) => Number(h.crash_point)).reverse();
            if (hist.length) {
                bars = hist;
                tokens = tokens.filter((x) => !x.endsWith("x")).concat(hist.slice(-12).map((v) => v.toFixed(2) + "x"));
            }
        } catch (e) { /* ignore */ }
        hud();
    }

    // ---------------------------------------------------------------- layers
    function drawFlag(t) {
        // five flowing ribbons in flag order; slow, wide waves across the upper half
        const bands = [[C.azure, 18, 0.26], [C.green, 16, 0.24], [C.gold, 10, 0.22], [C.orange, 16, 0.28], [C.red, 18, 0.26]];
        const base = H * (small ? 0.2 : 0.16), amp = H * 0.06;
        let off = 0;
        bands.forEach(([col, thick, alpha], b) => {
            const y0 = base + off;
            off += thick * (small ? 0.8 : 1.1);
            ctx.beginPath();
            for (let x = 0; x <= W + 20; x += 20) {
                const y = y0 + Math.sin(x / W * Math.PI * 2.2 + t / 2400 + b * 0.08) * amp + Math.sin(x / 210 + t / 1300) * 6;
                x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
            }
            for (let x = W + 20; x >= 0; x -= 20) {
                const y = y0 + thick + Math.sin(x / W * Math.PI * 2.2 + t / 2400 + b * 0.08 + 0.05) * amp + Math.sin(x / 210 + t / 1300) * 6;
                ctx.lineTo(x, y);
            }
            ctx.closePath();
            ctx.fillStyle = rgba(col, alpha * 0.9);
            ctx.fill();
        });
    }
    // ---------------------------------------------------------------- betting props drifting past
    // planes crossing with a red trail, footballs rolling, chips & cards floating up, real multipliers rising
    let props = [], nextProp = 0;
    function spawnProp(t) {
        const kinds = small ? ["plane", "ball", "chip", "mult"] : ["plane", "plane", "ball", "ball", "chip", "chip", "card", "mult", "mult"];
        const kind = kinds[Math.floor(Math.random() * kinds.length)];
        const p = { kind, born: t, rot: Math.random() * 6.28, vr: (Math.random() - 0.5) * 0.002, s: 1 + Math.random() * 0.7 };
        if (kind === "plane") {          // low-left to upper-right, like the Aviator curve
            Object.assign(p, { x: -60, y: H * (0.55 + Math.random() * 0.4), vx: 0.09 + Math.random() * 0.06, vy: -(0.03 + Math.random() * 0.04), trail: [] });
        } else if (kind === "ball") {    // rolls along the lower part of the screen with a bounce
            const dir = Math.random() < 0.5 ? 1 : -1;
            Object.assign(p, { x: dir > 0 ? -40 : W + 40, base: H * (0.72 + Math.random() * 0.22), vx: dir * (0.06 + Math.random() * 0.05), phase: Math.random() * 6 });
        } else if (kind === "mult") {    // a real recent Aviator result rising and fading
            const m = bars.length ? bars[Math.floor(Math.random() * bars.length)] : 1 + Math.random() * 9;
            Object.assign(p, { x: W * (0.05 + Math.random() * 0.9), y: H + 30, vy: -(0.03 + Math.random() * 0.03), text: m.toFixed(2) + "x", big: m >= 2 });
        } else {                          // chip / card float upward, turning slowly
            Object.assign(p, { x: W * (0.03 + Math.random() * 0.94), y: H + 40, vx: (Math.random() - 0.5) * 0.02, vy: -(0.025 + Math.random() * 0.035),
                               suit: ["♥", "♦", "♠", "♣"][Math.floor(Math.random() * 4)], rank: ["A", "K", "Q", "J", "10", "7"][Math.floor(Math.random() * 6)] });
        }
        props.push(p);
    }
    function drawPlane(x, y, sc, a) {
        ctx.save(); ctx.translate(x, y); ctx.rotate(-0.35); ctx.scale(sc, sc); ctx.globalAlpha = a;
        ctx.fillStyle = rgba(C.redHi, 1);
        ctx.beginPath(); ctx.moveTo(-22, 0); ctx.quadraticCurveTo(0, -7, 22, -2); ctx.quadraticCurveTo(26, 1, 22, 4); ctx.quadraticCurveTo(0, 7, -22, 2); ctx.fill();
        ctx.fillStyle = rgba(C.white, 1);
        ctx.beginPath(); ctx.moveTo(-4, 1); ctx.lineTo(8, 1); ctx.lineTo(0, 14); ctx.closePath(); ctx.fill();      // wing
        ctx.beginPath(); ctx.moveTo(-20, 0); ctx.lineTo(-26, -10); ctx.lineTo(-16, -1); ctx.closePath(); ctx.fill(); // tail
        ctx.fillStyle = rgba(C.greenHi, 1); ctx.fillRect(-14, -1, 24, 2);                                          // flag stripe
        ctx.restore();
    }
    function drawBall(x, y, r, rot, a) {
        ctx.save(); ctx.translate(x, y); ctx.rotate(rot); ctx.globalAlpha = a;
        ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(0, 0, r, 0, 6.28); ctx.fill();
        ctx.fillStyle = "#111";
        const patch = (cx, cy, pr) => { ctx.beginPath(); for (let i = 0; i < 5; i++) { const an = -Math.PI / 2 + i * 1.2566; ctx.lineTo(cx + Math.cos(an) * pr, cy + Math.sin(an) * pr); } ctx.closePath(); ctx.fill(); };
        patch(0, 0, r * 0.38);
        for (let i = 0; i < 5; i++) { const an = -Math.PI / 2 + i * 1.2566; patch(Math.cos(an) * r * 0.88, Math.sin(an) * r * 0.88, r * 0.28); }
        ctx.restore();
    }
    function drawChip(x, y, r, rot, a) {
        ctx.save(); ctx.translate(x, y); ctx.rotate(rot); ctx.globalAlpha = a;
        const cols = ["#1EB4E6", "#E2233B", "#F28C28"];
        for (let i = 0; i < 6; i++) { ctx.fillStyle = i % 2 ? "#fff" : cols[i / 2 % 3 | 0]; ctx.beginPath(); ctx.moveTo(0, 0); ctx.arc(0, 0, r, i * 1.047, (i + 1) * 1.047); ctx.fill(); }
        ctx.fillStyle = "#DE2010"; ctx.beginPath(); ctx.arc(0, 0, r * 0.62, 0, 6.28); ctx.fill();
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.arc(0, 0, r * 0.5, 0, 6.28); ctx.stroke(); ctx.setLineDash([]);
        ctx.restore();
    }
    function drawCard(x, y, sc, rot, a, rank, suit) {
        ctx.save(); ctx.translate(x, y); ctx.rotate(rot); ctx.scale(sc, sc); ctx.globalAlpha = a;
        ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.roundRect ? ctx.roundRect(-14, -20, 28, 40, 4) : ctx.rect(-14, -20, 28, 40); ctx.fill();
        ctx.fillStyle = suit === "♥" || suit === "♦" ? "#DE2010" : "#000";
        ctx.font = "800 11px Outfit, sans-serif"; ctx.fillText(rank, -11, -8);
        ctx.font = "18px serif"; ctx.textAlign = "center"; ctx.fillText(suit, 0, 12);
        ctx.restore();
    }
    function drawProps(t, dt) {
        if (!reduced && t > nextProp && props.length < (small ? 7 : 14)) { spawnProp(t); nextProp = t + 600 + Math.random() * 1100; }
        props = props.filter((p) => {
            p.rot += p.vr * dt;
            if (p.kind === "plane") {
                p.x += p.vx * dt; p.y += p.vy * dt;
                p.trail.push([p.x, p.y]); if (p.trail.length > 40) p.trail.shift();
                ctx.lineWidth = 2.5; ctx.strokeStyle = rgba(C.redHi, 0.55); ctx.beginPath();
                p.trail.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke();
                drawPlane(p.x, p.y, p.s, 0.8);
                return p.x < W + 80 && p.y > -80;
            }
            if (p.kind === "ball") {
                p.x += p.vx * dt; p.phase += dt * 0.006;
                const y = p.base - Math.abs(Math.sin(p.phase)) * 38 * p.s;
                ctx.fillStyle = rgba(C.black, 0.35); ctx.beginPath(); ctx.ellipse(p.x, p.base + 12 * p.s, 10 * p.s, 3, 0, 0, 6.28); ctx.fill();
                drawBall(p.x, y, 13 * p.s, p.x / (13 * p.s), 0.75);
                return p.x > -60 && p.x < W + 60;
            }
            if (p.kind === "mult") {
                p.y += p.vy * dt;
                const life = Math.min(1, (H + 30 - p.y) / (H * 0.25)), fade = Math.max(0, Math.min(1, p.y / (H * 0.35)));
                ctx.font = `900 ${Math.round((p.big ? 22 : 16) * p.s)}px Outfit, sans-serif`;
                ctx.fillStyle = rgba(p.big ? C.greenHi : C.white, 0.65 * life * fade);
                ctx.fillText(p.text, p.x, p.y);
                return p.y > -30;
            }
            p.x += p.vx * dt; p.y += p.vy * dt;
            const a = 0.75 * Math.max(0, Math.min(1, p.y / (H * 0.3)));
            if (p.kind === "chip") drawChip(p.x, p.y, 13 * p.s, p.rot, a);
            else drawCard(p.x, p.y, p.s, p.rot, a, p.rank, p.suit);
            return p.y > -50;
        });
    }
    function drawRain(dt) {
        ctx.font = `600 ${small ? 9 : 10}px "JetBrains Mono", ui-monospace, monospace`;
        rain.forEach((r) => {
            r.y += r.v * dt / 1000;
            if (r.y > H + 60) { r.y = -40; r.txt = token(); }
            const live = /'|HT/.test(r.txt), mult = r.txt.endsWith("x");
            const col = live ? C.redHi : mult ? C.greenHi : C.white;
            ctx.fillStyle = rgba(col, (live ? 0.75 : mult ? 0.55 : 0.28) * r.a);
            ctx.save(); ctx.translate(r.x, r.y); ctx.rotate(Math.PI / 2); ctx.fillText(r.txt, 0, 0); ctx.restore();
        });
    }
    function star(x, y, r) {
        ctx.beginPath();
        for (let i = 0; i < 10; i++) {
            const rad = i % 2 ? r * 0.42 : r, a = -Math.PI / 2 + i * Math.PI / 5;
            ctx.lineTo(x + Math.cos(a) * rad, y + Math.sin(a) * rad);
        }
        ctx.closePath(); ctx.fill();
    }
    function drawNet(t, dt) {
        nodes.forEach((n) => {
            n.x = n.bx + Math.sin(t / 2600 + n.ph) * 10; n.y = n.by + Math.cos(t / 3100 + n.ph) * 8;
            const dx = n.x - mouse.x, dy = n.y - mouse.y, d = Math.hypot(dx, dy);
            if (d < 140 && d > 0) { n.x += dx / d * (140 - d) * 0.25; n.y += dy / d * (140 - d) * 0.25; n.act = Math.max(n.act, 0.6); }
            n.act *= 0.96;
        });
        ctx.lineWidth = 1;
        edges.forEach(([i, j]) => {
            const a = nodes[i], b = nodes[j];
            ctx.strokeStyle = rgba(C.white, 0.07 + 0.3 * Math.max(a.act, b.act));
            ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        });
        if (!reduced && Math.random() < (small ? 0.25 : 0.5) && edges.length) {
            const e = edges[Math.floor(Math.random() * edges.length)];
            if (nodes[e[0]].l === 0 || Math.random() < 0.3) pulses.push({ e, p: 0, v: 0.6 + Math.random() * 0.8, win: Math.random() < 0.5 });
        }
        const lastLayer = nodes.length ? nodes[nodes.length - 1].l : 0;
        pulses = pulses.filter((pu) => {
            pu.p += pu.v * dt / 1000;
            const a = nodes[pu.e[0]], b = nodes[pu.e[1]];
            if (pu.p >= 1) {
                b.act = 1;
                const next = edges.filter((e) => e[0] === pu.e[1]);
                if (next.length && Math.random() < 0.7) { pu.e = next[Math.floor(Math.random() * next.length)]; pu.p = 0; return true; }
                if (b.l === lastLayer) rings.push({ x: b.x, y: b.y, r: 4, a: 0.7, win: pu.win });
                return false;
            }
            const x = a.x + (b.x - a.x) * pu.p, y = a.y + (b.y - a.y) * pu.p, col = pu.win ? C.greenHi : C.redHi;
            ctx.fillStyle = rgba(col, 0.95); ctx.beginPath(); ctx.arc(x, y, 2.2, 0, 6.28); ctx.fill();
            ctx.fillStyle = rgba(col, 0.22); ctx.beginPath(); ctx.arc(x, y, 6.5, 0, 6.28); ctx.fill();
            return true;
        });
        nodes.forEach((n) => {
            ctx.fillStyle = rgba(C.white, 0.45 + 0.55 * n.act);
            if (n.star) star(n.x, n.y, 4 + 3 * n.act);
            else { ctx.beginPath(); ctx.arc(n.x, n.y, 2.2 + 2.4 * n.act, 0, 6.28); ctx.fill(); }
            if (n.act > 0.3) {
                ctx.strokeStyle = rgba(n.l % 2 ? C.greenHi : C.redHi, 0.45 * n.act);
                ctx.beginPath(); ctx.arc(n.x, n.y, 9 * n.act + 4, 0, 6.28); ctx.stroke();
            }
        });
        rings = rings.filter((r) => {
            r.r += dt * 0.06; r.a -= dt * 0.0012;
            ctx.strokeStyle = rgba(r.win ? C.greenHi : C.redHi, Math.max(0, r.a));
            ctx.beginPath(); ctx.arc(r.x, r.y, r.r, 0, 6.28); ctx.stroke();
            return r.a > 0;
        });
        if (mouse.x > 0) nodes.forEach((n) => {
            const d = Math.hypot(n.x - mouse.x, n.y - mouse.y);
            if (d < 180) { ctx.strokeStyle = rgba(C.white, 0.22 * (1 - d / 180)); ctx.beginPath(); ctx.moveTo(n.x, n.y); ctx.lineTo(mouse.x, mouse.y); ctx.stroke(); }
        });
    }
    function drawScan(t) {
        const y = (t / 18) % (H + 200) - 100;
        const g = ctx.createLinearGradient(0, y - 60, 0, y);
        g.addColorStop(0, rgba(C.white, 0)); g.addColorStop(1, rgba(C.white, 0.06));
        ctx.fillStyle = g; ctx.fillRect(0, y - 60, W, 60);
        // the scan line itself carries the flag: red | black | orange
        ctx.fillStyle = rgba(C.redHi, 0.35); ctx.fillRect(0, y, W / 3, 1);
        ctx.fillStyle = rgba(C.white, 0.2); ctx.fillRect(W / 3, y, W / 3, 1);
        ctx.fillStyle = rgba(C.orange, 0.4); ctx.fillRect(2 * W / 3, y, W / 3, 1);
    }

    // ---------------------------------------------------------------- HUD (real numbers only)
    const hudFeed = document.getElementById("ny-hud-feed"), hudScan = document.getElementById("ny-hud-scan");
    function hud() {
        if (hudFeed) hudFeed.firstChild.textContent =
            `feeds: ${liveCount} match${liveCount === 1 ? "" : "es"} live · ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
    }
    let si = 0;
    setInterval(() => {
        if (!hudScan) return;
        hudScan.firstChild.textContent = liveNames.length
            ? `pricing ${liveNames[si++ % liveNames.length]} · in-play`
            : `aviator: ${bars.length ? bars[bars.length - 1].toFixed(2) + "x last round" : "warming up"}`;
    }, 1800);

    // ---------------------------------------------------------------- loop
    function frame(now) {
        const dt = Math.min(64, now - last || 16);
        if (!reduced && now - last < 30) { requestAnimationFrame(frame); return; }   // ~30 fps is plenty
        last = now;
        const t = now - t0;
        ctx.clearRect(0, 0, W, H);
        drawFlag(reduced ? 0 : t);
        drawProps(reduced ? 0 : t, reduced ? 0 : dt);
        drawRain(reduced ? 0 : dt);
        drawNet(reduced ? 0 : t, reduced ? 0 : dt);
        if (!reduced) drawScan(t);
        if (!reduced && !document.hidden) requestAnimationFrame(frame);
    }
    document.addEventListener("visibilitychange", () => { if (!document.hidden && !reduced) { last = 0; requestAnimationFrame(frame); } });
    window.addEventListener("resize", () => { resize(); if (reduced) frame(performance.now()); });
    window.addEventListener("pointermove", (e) => { mouse.x = e.clientX; mouse.y = e.clientY; }, { passive: true });
    window.addEventListener("pointerleave", () => { mouse.x = mouse.y = -9999; });

    resize();
    feed(); setInterval(() => { if (!document.hidden) feed(); }, 15000);
    requestAnimationFrame(frame);
})();
