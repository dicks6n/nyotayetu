/* Live table: shared rounds from the server clock, chip placement synced to the wallet, and game scenes. Everything visual is a pure function of (server time, round state), so a
   player who joins mid-spin sees exactly where the ball is. */
(function () {
    "use strict";
    const CFG = JSON.parse(document.getElementById("liveCfg").textContent);
    const { api, toast, fmt, setBalance } = window.Luma;
    const CUR = window.LUMA.currency;
    const $ = (s, r = document) => r.querySelector(s);
    const GAME = CFG.game, RED = new Set(CFG.red), WHEEL = CFG.wheel;
    const colorOf = (n) => (n === 0 ? "green" : RED.has(n) ? "red" : "black");
    const short = (v) => (v >= 1000 ? +(v / 1000).toFixed(1) + "K" : String(+v));
    const sum = (o) => Object.values(o).reduce((a, b) => a + Number(b), 0);

    // ------------------------------------------------------------------ cards
    const RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"], SUITS = ["♠", "♥", "♦", "♣"];
    const cardHTML = (c, cls = "") => `<div class="pc ${[1, 2].includes(Math.floor(c / 13)) ? "red" : ""} ${cls}"><b>${RANKS[c % 13]}</b><i>${SUITS[Math.floor(c / 13)]}</i><em>${SUITS[Math.floor(c / 13)]}</em></div>`;
    const bacValue = (c) => Math.min((c % 13) + 1, 10) % 10;
    const bacTotal = (cs) => cs.reduce((a, c) => a + bacValue(c), 0) % 10;
    const diceHTML = (n, cls = "") => `<div class="die d${n} ${cls}">${"<i></i>".repeat(n)}</div>`;

    // ------------------------------------------------------------------ server clock & state
    let offset = 0, haveClock = false, S = null, roundSeen = null;
    const now = () => Date.now() / 1000 + offset;
    let spots = {}, serverSpots = {}, undoStack = [], syncTimer = null, syncing = false, dirty = false, rebet = {};
    let chip = CFG.chips.includes(10) ? 10 : CFG.chips[0];
    const said = {};

    async function poll() {
        try {
            const t0 = Date.now();
            const d = await api(`/live-casino/api/${CFG.slug}/state/`);
            const est = d.server_time + (Date.now() - t0) / 2000 - Date.now() / 1000;
            offset = haveClock ? offset * 0.7 + est * 0.3 : est;
            haveClock = true;
            onState(d);
        } catch (e) { /* network blip: keep animating, retry */ }
        setTimeout(poll, document.hidden ? 4000 : 1000);
    }

    function onState(d) {
        const fresh = !S || d.round !== S.round;
        S = d;
        if (fresh) {
            spots = numeric(d.my_bets || {}); serverSpots = { ...spots }; undoStack = [];
            scene.reset(); clearWinners(); $("#win").classList.remove("on");
        } else if (!dirty && !syncing && d.my_bets) {
            spots = numeric(d.my_bets); serverSpots = { ...spots };
        }
        if (d.rebet) rebet = numeric(d.rebet);
        if (d.balance !== undefined) { setBalance(d.balance); $("#ltBal").textContent = `${CUR} ${fmt(d.balance)}`; }
        $("#ltRound").textContent = "#" + d.round;
        $("#counts").textContent = `👁 ${d.watching}${d.players ? ` · 🎲 ${d.players}` : ""}`;
        $("#seedHash").textContent = d.seed_hash;
        if (d.previous && d.previous.seed) {
            $("#prevSeed").innerHTML = `Round #${d.previous.seq} seed: <code>${d.previous.seed}</code> · <a href="/live-casino/api/${CFG.slug}/round/${d.previous.seq}/" target="_blank" rel="noopener">verify</a>`;
        }
        renderHistory(d.history);
        renderChips();
    }
    const numeric = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Number(v)]));

    // ------------------------------------------------------------------ phase (local, smooth)
    function phase(t) {
        if (!S) return "wait";
        if (t < S.betting_ends_at) return "betting";
        if (t < S.settles_at) return "revealing";
        if (t < S.next_round_at) return "result";
        return "wait";
    }

    // ------------------------------------------------------------------ chips & betting
    const chipsEl = $("#chips");
    chipsEl.innerHTML = CFG.chips.map((v, i) => `<button type="button" class="chip c${i}" data-v="${v}">${short(v)}</button>`).join("");
    const markChip = () => chipsEl.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", Number(b.dataset.v) === chip));
    chipsEl.addEventListener("click", (e) => { const b = e.target.closest(".chip"); if (b) { chip = Number(b.dataset.v); markChip(); } });
    markChip();

    function canBet() {
        if (!CFG.loggedIn) {
            toast("Log in to play ✨", "error");
            setTimeout(() => { location.href = window.LUMA.loginUrl + "?next=" + encodeURIComponent(location.pathname); }, 900);
            return false;
        }
        if (phase(now()) !== "betting") { toast("No more bets — next round soon", "error"); return false; }
        return true;
    }

    function addBets(list) {          // list of [spot, amount]
        if (!canBet()) return;
        const next = { ...spots };
        list.forEach(([s, a]) => { next[s] = (next[s] || 0) + a; });
        if (sum(next) > CFG.max) { toast(`Table limit is ${CUR} ${CFG.max.toLocaleString()} per round`, "error"); return; }
        undoStack.push({ ...spots });
        spots = next;
        renderChips(); scheduleSync();
    }

    function setSpots(next, pushUndo = true) {
        if (!canBet()) return;
        if (sum(next) > CFG.max) { toast(`Table limit is ${CUR} ${CFG.max.toLocaleString()} per round`, "error"); return; }
        if (pushUndo) undoStack.push({ ...spots });
        spots = next; renderChips(); scheduleSync();
    }

    $("#undoBtn").addEventListener("click", () => { if (undoStack.length) setSpots(undoStack.pop(), false); });
    $("#clearBtn").addEventListener("click", () => { if (Object.keys(spots).length) setSpots({}); });
    $("#doubleBtn").addEventListener("click", () => { if (Object.keys(spots).length) setSpots(Object.fromEntries(Object.entries(spots).map(([k, v]) => [k, v * 2]))); });
    $("#rebetBtn").addEventListener("click", () => {
        if (!Object.keys(rebet).length) { toast("No previous bets at this table yet"); return; }
        setSpots({ ...rebet });
    });

    function scheduleSync() { dirty = true; clearTimeout(syncTimer); syncTimer = setTimeout(sync, 280); }
    async function sync() {
        if (syncing) { scheduleSync(); return; }
        syncing = true; dirty = false;
        const want = { ...spots };
        try {
            const r = await api(`/live-casino/api/${CFG.slug}/bet/`, { round: S.round, spots: want });
            serverSpots = numeric(r.spots);
            if (!dirty) spots = { ...serverSpots };
            setBalance(r.balance); $("#ltBal").textContent = `${CUR} ${fmt(r.balance)}`;
        } catch (e) {
            toast(e.message, "error");
            spots = { ...serverSpots };
            if (e.data && e.data.balance) { setBalance(e.data.balance); $("#ltBal").textContent = `${CUR} ${fmt(e.data.balance)}`; }
        }
        syncing = false;
        renderChips();
        if (dirty) sync();
    }

    // ------------------------------------------------------------------ boards
    const board = $("#board"), overlay = $("#overlay");
    const spotBtn = (spot, label, cls = "", style = "") => `<button type="button" class="sp ${cls}" data-spot="${spot}" style="${style}">${label}</button>`;

    function rouletteBoard() {
        // each cell carries desktop (--gc/--gr) and phone (--mc/--mr) grid positions; phones show the layout upright
        const pos = (gc, gr, mc, mr) => `--gc:${gc};--gr:${gr};--mc:${mc};--mr:${mr}`;
        let h = `<div class="rb">` + spotBtn("n:0", "0", "green zero", pos("1", "1/4", "2/5", "1"));
        for (let n = 1; n <= 36; n++) {
            h += spotBtn("n:" + n, n, colorOf(n), pos(Math.ceil(n / 3) + 1, 3 - ((n - 1) % 3), 2 + ((n - 1) % 3), 2 + Math.floor((n - 1) / 3)));
        }
        [1, 2, 3].forEach((k) => { h += spotBtn("column:" + k, "2to1", "out", pos(14, 4 - k, 1 + k, 14)); });
        ["1st 12", "2nd 12", "3rd 12"].forEach((l, i) => { h += spotBtn("dozen:" + (i + 1), l, "out", pos(`${2 + i * 4}/span 4`, 4, 1, `${2 + i * 4}/span 4`)); });
        [["low", "1-18"], ["even", "Even"], ["red", "<span class='dm red'></span>"], ["black", "<span class='dm black'></span>"], ["odd", "Odd"], ["high", "19-36"]]
            .forEach(([sp, l], i) => { h += spotBtn(sp, l, "out", pos(`${2 + i * 2}/span 2`, 5, 5, `${2 + i * 2}/span 2`)); });
        return h + `</div>` + racetrack();
    }

    // racetrack: wheel order around a stadium; click a number for neighbours, the inner zones for call bets
    const CALLS = {
        tier: [["n:5-8", 1], ["n:10-11", 1], ["n:13-16", 1], ["n:23-24", 1], ["n:27-30", 1], ["n:33-36", 1]],
        orphelins: [["n:1", 1], ["n:6-9", 1], ["n:14-17", 1], ["n:17-20", 1], ["n:31-34", 1]],
        voisins: [["n:0-2-3", 2], ["n:4-7", 1], ["n:12-15", 1], ["n:18-21", 1], ["n:19-22", 1], ["n:25-26-28-29", 2], ["n:32-35", 1]],
        zero: [["n:0-3", 1], ["n:12-15", 1], ["n:26", 1], ["n:32-35", 1]],
    };
    function racetrack() {
        const R = 60, cy = 75, xl = 75, xr = 525, segs = [Math.PI / 2 * R, xr - xl, Math.PI * R, xr - xl, Math.PI / 2 * R];
        const P = segs.reduce((a, b) => a + b, 0);
        const at = (s) => {
            if (s < segs[0]) { const a = s / R; return [xr + R * Math.cos(a), cy + R * Math.sin(a)]; }
            s -= segs[0]; if (s < segs[1]) return [xr - s, cy + R];
            s -= segs[1]; if (s < segs[2]) { const a = Math.PI / 2 + s / R; return [xl + R * Math.cos(a), cy + R * Math.sin(a)]; }
            s -= segs[2]; if (s < segs[3]) return [xl + s, cy - R];
            s -= segs[3]; const a = -Math.PI / 2 + s / R; return [xr + R * Math.cos(a), cy + R * Math.sin(a)];
        };
        let svg = `<svg class="race" viewBox="0 0 600 150" role="group" aria-label="Racetrack">
            <rect x="${xl - R - 14}" y="${cy - R - 14}" width="${xr - xl + 2 * R + 28}" height="${2 * R + 28}" rx="${R + 14}" class="rt-bg"/>
            <rect x="${xl - 30}" y="${cy - R + 16}" width="${xr - xl + 60}" height="${2 * R - 32}" rx="${R - 16}" class="rt-in"/>`;
        [["tier", "Tier", 105, 160], ["orphelins", "Orphelins", 248, 165], ["voisins", "Voisins", 380, 150], ["zero", "Zero", 500, 90]]
            .forEach(([k, l, x, w]) => { svg += `<g class="rt-call" data-call="${k}"><rect x="${x - w / 2}" y="${cy - 26}" width="${w}" height="52" rx="10"/><text x="${x}" y="${cy + 6}">${l}</text></g>`; });
        WHEEL.forEach((n, i) => {
            const [x, y] = at((i * P) / 37);
            svg += `<g class="rt-n ${colorOf(n)}" data-n="${n}"><circle cx="${x}" cy="${y}" r="15"/><text x="${x}" y="${y + 5}">${n}</text></g>`;
        });
        return `<div class="race-wrap" id="race" hidden>${svg}</svg><p class="muted small">Tap a number for a neighbours bet (it and two either side) · tap a zone for a call bet.</p></div>`;
    }

    function baccaratBoard() {
        return `<div class="bb">${spotBtn("player_pair", "<b>P Pair</b><small>11:1</small>", "pair player")}
            ${spotBtn("player", "<b>PLAYER</b><small>1:1</small>", "big player")}
            ${spotBtn("tie", "<b>TIE</b><small>8:1</small>", "tie")}
            ${spotBtn("banker", "<b>BANKER</b><small>0.95:1</small>", "big banker")}
            ${spotBtn("banker_pair", "<b>B Pair</b><small>11:1</small>", "pair banker")}</div>`;
    }

    function sicboBoard() {
        let h = `<div class="sb"><div class="sb-row top">${spotBtn("small", "<b>SMALL</b><small>4–10 · 1:1</small>", "big")}
            ${spotBtn("odd", "<b>ODD</b><small>1:1</small>")}${spotBtn("any_triple", "<b>ANY TRIPLE</b><small>30:1</small>", "triple")}
            ${spotBtn("even", "<b>EVEN</b><small>1:1</small>")}${spotBtn("big", "<b>BIG</b><small>11–17 · 1:1</small>", "big")}</div><div class="sb-row totals">`;
        for (let t = 4; t <= 17; t++) h += spotBtn("total:" + t, `<b>${t}</b><small>${CFG.total_pays[t]}:1</small>`);
        h += `</div><div class="sb-row singles">`;
        for (let d = 1; d <= 6; d++) h += spotBtn("single:" + d, diceHTML(d, "mini") + "<small>1:1 · 2:1 · 3:1</small>");
        return h + `</div></div>`;
    }

    const andarBoard = () => `<div class="ab">${spotBtn("andar", "<b>ANDAR</b><small>0.9:1</small>", "big andar")}${spotBtn("bahar", "<b>BAHAR</b><small>1:1</small>", "big bahar")}</div>`;

    board.innerHTML = { roulette: rouletteBoard, baccarat: baccaratBoard, sicbo: sicboBoard, andar_bahar: andarBoard }[GAME]();
    board.addEventListener("click", (e) => {
        const b = e.target.closest(".sp");
        if (b) { addBets([[b.dataset.spot, chip]]); return; }
        const rn = e.target.closest(".rt-n");
        if (rn) {
            const i = WHEEL.indexOf(Number(rn.dataset.n));
            addBets([-2, -1, 0, 1, 2].map((k) => ["n:" + WHEEL[(i + k + 37) % 37], chip]));
            return;
        }
        const rc = e.target.closest(".rt-call");
        if (rc) addBets(CALLS[rc.dataset.call].map(([s, k]) => [s, chip * k]));
    });
    const raceBtn = $("#raceBtn");
    if (raceBtn) raceBtn.addEventListener("click", () => { const r = $("#race"); r.hidden = !r.hidden; renderChips(); });

    // chips drawn on the layout; split/corner/street chips sit on the centroid of their numbers
    let chipKey = "", drawn = {};
    function renderChips(force) {
        const box = overlay.getBoundingClientRect();
        const key = JSON.stringify([spots, serverSpots, Math.round(box.width), Math.round(box.height)]);
        if (key === chipKey && force !== true) return;
        chipKey = key;
        overlay.innerHTML = "";
        let total = 0;
        Object.entries(spots).forEach(([s, a]) => {
            total += a;
            let pts = [];
            const el = board.querySelector(`[data-spot="${s}"]`);
            if (el) pts = [el];
            else if (s.startsWith("n:")) pts = s.slice(2).split("-").map((n) => board.querySelector(`[data-spot="n:${n}"]`)).filter(Boolean);
            if (!pts.length) return;
            let x = 0, y = 0;
            pts.forEach((p) => { const r = p.getBoundingClientRect(); x += r.left + r.width / 2; y += r.top + r.height / 2; });
            const c = document.createElement("span");
            const idx = Math.max(0, CFG.chips.filter((v) => v <= a).length - 1);
            c.className = `chip placed c${idx} ${serverSpots[s] === a ? "" : "pending"} ${drawn[s] === a ? "" : "new"}`;
            c.textContent = short(a);
            c.style.left = (x / pts.length - box.left) + "px"; c.style.top = (y / pts.length - box.top) + "px";
            overlay.appendChild(c);
        });
        drawn = { ...spots };
        $("#ltTotal").textContent = `${CUR} ${total.toLocaleString()}`;
    }
    addEventListener("resize", renderChips);

    function winningSpots(r) {
        if (GAME === "roulette") {
            const n = r.number, w = ["n:" + n];
            if (n) w.push(colorOf(n), n % 2 ? "odd" : "even", n <= 18 ? "low" : "high", "dozen:" + (Math.floor((n - 1) / 12) + 1), "column:" + ((n - 1) % 3 + 1));
            return w;
        }
        if (GAME === "baccarat") return [r.winner, ...(r.player_pair ? ["player_pair"] : []), ...(r.banker_pair ? ["banker_pair"] : [])];
        if (GAME === "sicbo") {
            const w = ["total:" + r.total, ...new Set(r.dice.map((d) => "single:" + d))];
            if (r.triple) w.push("any_triple");
            else w.push(r.total <= 10 ? "small" : "big", r.total % 2 ? "odd" : "even");
            return w;
        }
        return [r.winner];
    }
    function showWinners(r) { winningSpots(r).forEach((s) => { const el = board.querySelector(`[data-spot="${s}"]`); if (el) el.classList.add("win"); }); }
    function clearWinners() { board.querySelectorAll(".win").forEach((el) => el.classList.remove("win")); }

    // ------------------------------------------------------------------ history strip
    let histKey = "";
    function renderHistory(h) {
        const key = h.map((x) => x.seq).join(",");
        if (key === histKey) return;
        histKey = key;
        $("#hist").innerHTML = h.map(({ result: r }) => {
            if (GAME === "roulette") return `<span class="hr ${colorOf(r.number)}">${r.number}</span>`;
            if (GAME === "baccarat") return `<span class="hr bac ${r.winner}">${r.winner[0].toUpperCase()}<small>${r.player_total}-${r.banker_total}</small></span>`;
            if (GAME === "sicbo") return `<span class="hr sic ${r.triple ? "tri" : r.total <= 10 ? "sm" : "bg"}">${r.total}<small>${r.triple ? "T" : r.total <= 10 ? "S" : "B"}</small></span>`;
            return `<span class="hr ab ${r.winner}">${r.winner === "andar" ? "A" : "B"}</span>`;
        }).join("");
    }

    // ------------------------------------------------------------------ scenes
    const sceneEl = $("#scene");
    const scene = { roulette: rouletteScene, baccarat: baccaratScene, sicbo: sicboScene, andar_bahar: andarScene }[GAME]();

    function rouletteScene() {
        sceneEl.innerHTML = `<canvas id="wheel"></canvas>`;
        const cv = $("#wheel"), ctx = cv.getContext("2d");
        const off = document.createElement("canvas"), o = off.getContext("2d");
        const seg = (Math.PI * 2) / 37, SPIN = 8.2;
        const ease = (p) => 1 - Math.pow(1 - p, 3);
        function drawWheel(S2, rot, ball) {
            if (off.width !== S2) off.width = off.height = S2;
            const r = S2 / 2;
            o.clearRect(0, 0, S2, S2);
            const wood = o.createRadialGradient(r, r, r * .6, r, r, r);
            wood.addColorStop(0, "#5a2d0c"); wood.addColorStop(.8, "#3b1d08"); wood.addColorStop(1, "#1c0d03");
            o.beginPath(); o.arc(r, r, r, 0, Math.PI * 2); o.fillStyle = wood; o.fill();
            o.beginPath(); o.arc(r, r, r * .9, 0, Math.PI * 2); o.fillStyle = "#151515"; o.fill();          // ball track
            WHEEL.forEach((n, i) => {
                const a0 = -Math.PI / 2 - seg / 2 + i * seg + rot;
                o.beginPath(); o.moveTo(r, r); o.arc(r, r, r * 0.8, a0, a0 + seg); o.closePath();
                o.fillStyle = { green: "#0a7a3a", red: "#b3001b", black: "#121212" }[colorOf(n)]; o.fill();
                o.strokeStyle = "#EF7D00"; o.lineWidth = Math.max(1, r * .006); o.stroke();
                o.save(); o.translate(r, r); o.rotate(a0 + seg / 2); o.translate(r * 0.72, 0); o.rotate(Math.PI / 2);
                o.fillStyle = "#fff"; o.font = `800 ${r * 0.07}px Outfit, sans-serif`; o.textAlign = "center"; o.textBaseline = "middle";
                o.fillText(n, 0, 0); o.restore();
            });
            o.beginPath(); o.arc(r, r, r * 0.6, 0, Math.PI * 2); o.fillStyle = "#2a1406"; o.fill();
            const cone = o.createRadialGradient(r * .85, r * .85, 2, r, r, r * .5);
            cone.addColorStop(0, "#f7e7a6"); cone.addColorStop(.35, "#c9a227"); cone.addColorStop(1, "#5b4310");
            o.beginPath(); o.arc(r, r, r * 0.42, 0, Math.PI * 2); o.fillStyle = cone; o.fill();
            for (let k = 0; k < 4; k++) {
                o.save(); o.translate(r, r); o.rotate(rot + k * Math.PI / 2);
                o.fillStyle = "#e9cf6a"; o.fillRect(-r * .02, -r * .4, r * .04, r * .8);
                o.beginPath(); o.arc(0, -r * .4, r * .035, 0, Math.PI * 2); o.fill(); o.restore();
            }
            if (ball) {
                const [ang, rad] = ball;
                const bx = r + Math.cos(ang) * r * rad, by = r + Math.sin(ang) * r * rad;
                o.beginPath(); o.arc(bx, by, r * 0.035, 0, Math.PI * 2);
                o.fillStyle = "#fff"; o.shadowColor = "rgba(255,255,255,.9)"; o.shadowBlur = r * .04; o.fill(); o.shadowBlur = 0;
            }
        }
        let restNumber = null;
        return {
            reset() {},
            draw(t, ph) {
                const dpr = Math.min(devicePixelRatio || 1, 2), W = sceneEl.clientWidth, H = sceneEl.clientHeight;
                if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = W * dpr; cv.height = H * dpr; }
                ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
                const D = Math.min(W * (W < 600 ? 0.8 : 0.5), H * 1.25), rot = (t * 0.55) % (Math.PI * 2);
                let ball = null;
                const res = S && S.result && S.result.number !== undefined ? S.result.number : null;
                if (res !== null && (ph === "revealing" || ph === "result")) {
                    const el = t - S.betting_ends_at, target = -Math.PI / 2 + WHEEL.indexOf(res) * seg;
                    const p = Math.min(1, el / SPIN);
                    const rel = target - (1 - ease(p)) * Math.PI * 14;
                    const drop = p < 0.72 ? 0.95 : 0.95 - (p - 0.72) / 0.28 * 0.2 + Math.sin(p * 60) * 0.015 * (1 - p);
                    ball = [rot + rel, p >= 1 ? 0.75 : drop];
                    if (p >= 1) restNumber = res;
                } else if (restNumber !== null || (S && S.history && S.history.length)) {
                    const n = restNumber !== null ? restNumber : S.history[0].result.number;
                    ball = [rot - Math.PI / 2 + WHEEL.indexOf(n) * seg, 0.75];
                }
                drawWheel(Math.round(D * dpr), rot, ball);
                const x = (W - D) / 2, y = H - D * 0.5 - H * 0.05;
                ctx.fillStyle = "rgba(0,0,0,.45)"; ctx.beginPath(); ctx.ellipse(x + D / 2, y + D * 0.29, D * 0.52, D * 0.13, 0, 0, Math.PI * 2); ctx.fill();
                ctx.drawImage(off, x, y, D, D * 0.5);
            },
            announce(r) {
                return `<b class="${r.color}">${r.number}</b> ${r.color.toUpperCase()}`;
            },
        };
    }

    function baccaratScene() {
        sceneEl.innerHTML = `<div class="bac"><div class="bac-side player"><h5>PLAYER <b id="pt">0</b></h5><div class="bac-cards" id="pc"></div></div>
            <div class="bac-side banker"><h5>BANKER <b id="bt">0</b></h5><div class="bac-cards" id="bc"></div></div></div>`;
        let shown = -1;
        return {
            reset() { shown = -1; $("#pc").innerHTML = $("#bc").innerHTML = ""; $("#pt").textContent = $("#bt").textContent = "0"; },
            draw(t, ph) {
                if (!S || !S.result.player || ph === "betting") { if (shown !== -1) this.reset(); return; }
                const r = S.result, order = [["p", 0], ["b", 0], ["p", 1], ["b", 1]];
                if (r.player.length > 2) order.push(["p", 2]);
                if (r.banker.length > 2) order.push(["b", 2]);
                const n = Math.max(0, Math.min(order.length, Math.floor((t - S.betting_ends_at - 0.8) / 1.2) + 1));
                if (n === shown) return;
                shown = n;
                const vis = { p: [], b: [] };
                order.slice(0, n).forEach(([side, i]) => vis[side].push(side === "p" ? r.player[i] : r.banker[i]));
                $("#pc").innerHTML = vis.p.map((c, i) => cardHTML(c, (i === 2 ? "third " : "") + "deal")).join("");
                $("#bc").innerHTML = vis.b.map((c, i) => cardHTML(c, (i === 2 ? "third " : "") + "deal")).join("");
                $("#pt").textContent = bacTotal(vis.p); $("#bt").textContent = bacTotal(vis.b);
            },
            announce(r) {
                return `<b class="${r.winner}">${r.winner.toUpperCase()}</b> P ${r.player_total} · B ${r.banker_total}`;
            },
        };
    }

    function sicboScene() {
        sceneEl.innerHTML = `<div class="sic"><div class="dome" id="dome"><div class="dice" id="dice"></div></div><div class="sic-total" id="sicTotal"></div></div>`;
        let state = "";
        return {
            reset() { state = ""; },
            draw(t, ph) {
                const dome = $("#dome");
                if (!S) return;
                if (ph === "revealing" && t - S.betting_ends_at < 3.2) {
                    dome.classList.add("shake");
                    if (Math.floor(t * 10) % 2 === 0) $("#dice").innerHTML = [0, 0, 0].map(() => diceHTML(1 + Math.floor(Math.random() * 6), "roll")).join("");
                    $("#sicTotal").textContent = ""; state = "shake"; return;
                }
                dome.classList.remove("shake");
                const r = ph === "betting" || !S.result.dice ? (S.history[0] && S.history[0].result) : S.result;
                const key = ph + (r ? r.dice.join("") : "");
                if (!r || key === state) return;
                state = key;
                $("#dice").innerHTML = r.dice.map((d) => diceHTML(d, ph === "betting" ? "old" : "land")).join("");
                $("#sicTotal").innerHTML = ph === "betting" ? "" : `<b>${r.total}</b> ${r.triple ? "TRIPLE" : r.total <= 10 ? "SMALL" : "BIG"}`;
            },
            announce(r) {
                return `<b>${r.total}</b> ${r.triple ? "TRIPLE" : r.total <= 10 ? "SMALL" : "BIG"}`;
            },
        };
    }

    function andarScene() {
        sceneEl.innerHTML = `<div class="ab-scene"><div class="joker" id="joker"></div><div class="ab-row andar"><h5>ANDAR</h5><div class="ab-cards" id="ac"></div></div>
            <div class="ab-row bahar"><h5>BAHAR</h5><div class="ab-cards" id="bcs"></div></div></div>`;
        let shown = -1, jok = null;
        return {
            reset() { shown = -1; jok = null; $("#ac").innerHTML = $("#bcs").innerHTML = ""; },
            draw(t, ph) {
                if (!S || S.result.joker === undefined) return;
                if (jok !== S.result.joker) { jok = S.result.joker; $("#joker").innerHTML = `<small>JOKER</small>${cardHTML(jok, "deal")}`; }
                if (ph === "betting" || !S.result.dealt) { if (shown > 0) this.reset(); return; }
                const d = S.result.dealt, span = Math.max(1, S.settles_at - S.betting_ends_at - 2.5);
                const n = Math.max(0, Math.min(d.length, Math.floor((t - S.betting_ends_at - 1) / (span / d.length)) + 1));
                if (n === shown) return;
                shown = n;
                const a = [], b = [];
                d.slice(0, n).forEach((c, i) => (i % 2 ? b : a).push(c));
                const last = (arr, side) => arr.slice(-9).map((c, i, x) => cardHTML(c, "deal" + (n === d.length && i === x.length - 1 && S.result.winner === side ? " match" : ""))).join("");
                $("#ac").innerHTML = last(a, "andar"); $("#bcs").innerHTML = last(b, "bahar");
            },
            announce(r) {
                return `<b class="${r.winner}">${r.winner.toUpperCase()}</b> WINS`;
            },
        };
    }

    // ------------------------------------------------------------------ timer & banner
    const arc = $("#timerArc"), num = $("#timerNum"), timer = $("#timer"), banner = $("#banner"), stage = $("#stage");
    const CIRC = 2 * Math.PI * 28;
    arc.style.strokeDasharray = CIRC;
    let lastPhase = "";

    function frame() {
        const t = now(), ph = phase(t);
        if (S && haveClock) {
            const key = S.round;
            if (ph === "betting") {
                const left = Math.max(0, S.betting_ends_at - t);
                num.textContent = Math.ceil(left);
                arc.style.strokeDashoffset = CIRC * (1 - left / CFG.betting);
                timer.classList.toggle("hot", left <= 5);
                timer.hidden = false;
                banner.className = "lt-banner"; banner.innerHTML = left > 5 ? "PLACE YOUR BETS" : "LAST BETS";
            } else {
                timer.hidden = true;
            }
            if (ph === "revealing") {
                banner.className = "lt-banner closed"; banner.textContent = "NO MORE BETS";
            }
            if (ph === "result" && S.result) {
                banner.className = "lt-banner res"; banner.innerHTML = scene.announce(S.result);
                if (!said[key + "res"]) {
                    said[key + "res"] = 1;
                    showWinners(S.result);
                    setTimeout(poll1, 400);          // fetch my result promptly
                }
                if (S.my_result && !said[key + "win"]) {
                    said[key + "win"] = 1;
                    const ret = Number(S.my_result.returned), staked = Number(S.my_result.staked);
                    if (ret > staked) {
                        $("#win").innerHTML = `<small>YOU WIN</small><b>${CUR} ${fmt(ret)}</b>`;
                        $("#win").classList.add("on");
                    }
                }
            }
            if (ph === "wait") { banner.className = "lt-banner"; banner.textContent = "NEXT ROUND…"; }
            board.classList.toggle("closed", ph !== "betting");
            stage.dataset.phase = ph;
            if (ph !== lastPhase && ph === "betting") { clearWinners(); $("#win").classList.remove("on"); }
            lastPhase = ph;
            scene.draw(t, ph);
        }
        requestAnimationFrame(frame);
    }
    async function poll1() { try { onState(await api(`/live-casino/api/${CFG.slug}/state/`)); } catch (e) { /* ignore */ } }

    // ------------------------------------------------------------------ tools
    $("#infoBtn").addEventListener("click", () => $("#info").showModal());
    $("#fullBtn").addEventListener("click", () => {
        const el = $("#lt");
        if (document.fullscreenElement) document.exitFullscreen();
        else if (el.requestFullscreen) el.requestFullscreen().catch(() => {});
    });

    poll();
    requestAnimationFrame(frame);
})();
