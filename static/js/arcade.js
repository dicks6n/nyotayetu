/* Arcade games: one page, one renderer per game family (see casino/arcade.py). */
(function () {
    "use strict";
    const X = JSON.parse(document.getElementById("xCfg").textContent);
    const C = window.Casino, { $, fmt, CUR, sound } = C;
    const info = X.info || {};
    const stage = $("#xStage"), ctl = $("#xControls");
    const url = (op) => `/casino/api/x/${X.slug}/${op}/`;
    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const xm = (m) => C.xfmt(m);
    const DICE = ["", "⚀", "⚁", "⚂", "⚃", "⚄", "⚅"];
    const card = (c) => window.Cards.html(c);
    let busy = false;

    function button(label, cls = "btn btn-gold btn-block x-go") {
        const b = document.createElement("button");
        b.type = "button"; b.className = cls; b.innerHTML = label;
        return b;
    }
    function groups(onChange) {
        const sel = {};
        (info.groups || []).forEach((g) => {
            const box = document.createElement("div");
            box.className = "x-group";
            box.innerHTML = `<div class="lbl"><span>${esc(g.key === "number" ? "Your number" : g.key[0].toUpperCase() + g.key.slice(1))}</span></div>
                <div class="x-opts ${g.options.length > 4 ? "many" : ""}">${g.options.map(([v, l, s], i) =>
                    `<button type="button" data-v="${esc(v)}" class="${i === 0 ? "on" : ""}"><b>${esc(l)}</b>${s ? `<small>${esc(s)}</small>` : ""}</button>`).join("")}</div>`;
            sel[g.key] = g.options[0][0];
            box.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
                if (busy) return;
                box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
                sel[g.key] = b.dataset.v; onChange && onChange(sel);
            }));
            ctl.appendChild(box);
        });
        return sel;
    }
    function note(text) {
        if (!text) return;
        const p = document.createElement("p");
        p.className = "x-note"; p.textContent = text; ctl.appendChild(p);
    }
    async function call(op, body, anchor) {
        if (busy) return null;
        busy = true;
        try {
            return await C.play(url(op), body);
        } catch (e) {
            if (e.message !== "login") window.Luma.toast(e.message, "error");
            return null;
        } finally { busy = false; }
    }
    const finish = (res, anchor) => C.settle(res.bet, res.balance, anchor || stage);

    // ================================================================== slot machine
    function slot() {
        const R = info.reels, ROWS = info.rows, S = info.symbols;
        stage.innerHTML = `<div class="x-reels r${R}" id="reels">${Array.from({ length: R }, (_, r) =>
            `<div class="x-reel">${Array.from({ length: ROWS }, (_, row) => `<div class="x-cell" data-r="${r}" data-row="${row}">${S[(r + row * 3) % S.length]}</div>`).join("")}</div>`).join("")}</div>
            <div class="x-win" id="winLine">${R === 5 ? "10 paylines · " : ""}${S[info.wild]} is wild</div>
            <details class="x-pays"><summary>Pay table (× your line bet)</summary><div class="x-paygrid">${info.pays.map((row, i) =>
                `<div><span class="sym">${S[i]}</span>${Object.entries(row).map(([k, v]) => `<span>${k}× <b>${v}</b></span>`).join("")}</div>`).reverse().join("")}</div>
                ${R === 5 ? `<p class="muted small">Your stake is split across 10 lines. Wins pay left to right from reel 1.</p>` : ""}</details>`;
        const spin = button("SPIN 🎰");
        ctl.appendChild(spin);
        const cells = () => [...stage.querySelectorAll(".x-cell")];
        spin.addEventListener("click", async () => {
            cells().forEach((c) => c.classList.remove("hit"));
            stage.classList.add("spinning");
            const shuffle = setInterval(() => cells().forEach((c) => { if (!c.dataset.stopped) c.textContent = S[Math.floor(Math.random() * S.length)]; }), 70);
            cells().forEach((c) => delete c.dataset.stopped);
            const res = await call("play", { amount: C.amount(), params: {} });
            if (!res) { clearInterval(shuffle); stage.classList.remove("spinning"); return; }
            const grid = res.bet.result.grid;
            for (let r = 0; r < R; r++) {
                await new Promise((ok) => setTimeout(ok, 140));
                for (let row = 0; row < ROWS; row++) {
                    const c = stage.querySelector(`.x-cell[data-r="${r}"][data-row="${row}"]`);
                    c.textContent = S[grid[row][r]]; c.dataset.stopped = 1;
                }
                sound.tick();
            }
            clearInterval(shuffle); stage.classList.remove("spinning");
            const wins = res.bet.result.wins;
            wins.forEach((w) => info.lines[w.line].slice(0, w.count).forEach((row, r) =>
                stage.querySelector(`.x-cell[data-r="${r}"][data-row="${row}"]`).classList.add("hit")));
            $("#winLine").innerHTML = wins.length ? `WIN <b>${fmt(res.bet.payout)} ${CUR}</b> · ${wins.map((w) => `${S[w.symbol]}×${w.count}`).join(" · ")}`
                : "No win — spin again";
            finish(res, $("#reels"));
        });
    }

    // ================================================================== scratch card
    function scratch() {
        const S = info.symbols;
        stage.innerHTML = `<div class="x-scratch" id="card">${Array.from({ length: 9 }, (_, i) => `<button type="button" class="x-sc" data-i="${i}" disabled>?</button>`).join("")}</div>
            <div class="x-win" id="winLine">Buy a card, then scratch all nine</div>
            <div class="x-legend">${S.map((s, i) => `<span>${s} <b>${xm(info.prizes[i])}</b></span>`).join("")}</div>`;
        const buy = button("BUY CARD 🎟️"), all = button("Reveal all", "btn btn-ghost btn-block");
        ctl.appendChild(buy); ctl.appendChild(all);
        let res = null;
        const done = () => {
            const left = stage.querySelectorAll(".x-sc:not(.open)").length;
            if (left || !res) return;
            const t = res.bet.result.tier;
            if (t !== null) stage.querySelectorAll(".x-sc").forEach((c) => { if (Number(c.dataset.s) === t) c.classList.add("hit"); });
            $("#winLine").innerHTML = t !== null ? `Three ${S[t]} — you win <b>${fmt(res.bet.payout)} ${CUR}</b>` : "No match this time";
            finish(res, $("#card")); res = null; buy.disabled = false;
        };
        stage.addEventListener("click", (e) => {
            const c = e.target.closest(".x-sc");
            if (!c || c.disabled || c.classList.contains("open")) return;
            c.classList.add("open"); c.textContent = S[c.dataset.s]; sound.click(); done();
        });
        all.addEventListener("click", () => { stage.querySelectorAll(".x-sc:not(.open)").forEach((c) => { if (!c.disabled) { c.classList.add("open"); c.textContent = S[c.dataset.s]; } }); done(); });
        buy.addEventListener("click", async () => {
            const r = await call("play", { amount: C.amount(), params: {} });
            if (!r) return;
            res = r; buy.disabled = true;
            stage.querySelectorAll(".x-sc").forEach((c, i) => { c.className = "x-sc"; c.disabled = false; c.textContent = "?"; c.dataset.s = r.bet.result.cells[i]; });
            $("#winLine").textContent = "Scratch the panels!";
        });
    }

    // ================================================================== limbo
    function limbo() {
        stage.innerHTML = `<div class="x-limbo"><div class="x-big" id="big">1.00x</div><div class="muted" id="sub">Set your target and launch</div></div>`;
        ctl.insertAdjacentHTML("beforeend", `<div class="x-group"><div class="lbl"><span>Target multiplier</span><span id="chance"></span></div>
            <input class="input" id="target" inputmode="decimal" value="2.00"></div>`);
        const t = $("#target"), chance = () => { const v = Math.max(1.01, Number(t.value) || 2); $("#chance").textContent = `win chance ${(info.rtp * 100 / v).toFixed(2)}%`; };
        t.addEventListener("input", chance); chance();
        const go = button("LAUNCH 🚀"); ctl.appendChild(go);
        go.addEventListener("click", async () => {
            const res = await call("play", { amount: C.amount(), params: { target: t.value } });
            if (!res) return;
            const target = Number(res.bet.params.target), out = Number(res.bet.result.result), big = $("#big");
            big.className = "x-big"; const t0 = performance.now();
            const step = (now) => {
                const p = Math.min(1, (now - t0) / 650), v = 1 + (out - 1) * (1 - Math.pow(1 - p, 3));
                big.textContent = v.toFixed(2) + "x";
                if (p < 1) requestAnimationFrame(step);
                else { big.classList.add(out >= target ? "win" : "lose"); $("#sub").textContent = out >= target ? `Beat ${target.toFixed(2)}x — won ${fmt(res.bet.payout)} ${CUR}` : `Needed ${target.toFixed(2)}x`; finish(res, big); }
            };
            requestAnimationFrame(step);
        });
    }

    // ================================================================== pick games (coin, rps, number, box, cards, dice)
    const RESULT = {
        "coin-flip": (r, p) => `<div class="x-coin ${r.side}">${r.side === "heads" ? "🪙" : "🦅"}</div><p>${r.side.toUpperCase()}</p>`,
        "rock-paper-scissors": (r, p) => { const E = { rock: "✊", paper: "✋", scissors: "✌️" };
            return `<div class="x-vs"><div><small>YOU</small><span>${E[p.hand]}</span></div><b>VS</b><div><small>HOUSE</small><span>${E[r.house]}</span></div></div><p>${r.outcome === "tie" ? "Draw — stake returned" : r.outcome === "win" ? "You win!" : "House wins"}</p>`; },
        "lucky-number": (r) => `<div class="x-big">${r.number}</div>`,
        "mystery-box": (r, p) => `<div class="x-boxes">${["🎁", "🧰", "💼"].map((b, i) => `<div class="${String(i + 1) === p.box ? "open" : ""}">${b}${String(i + 1) === p.box ? `<b>${xm(r.prize)}</b>` : ""}</div>`).join("")}</div>`,
        "dragon-tiger": (r) => `<div class="x-vs"><div><small>🐉 DRAGON</small>${card(r.dragon)}</div><b>VS</b><div><small>🐯 TIGER</small>${card(r.tiger)}</div></div><p>${r.winner.toUpperCase()}${r.winner === "tie" ? "" : " WINS"}</p>`,
        "casino-war": (r) => `<div class="x-vs"><div><small>YOU</small>${card(r.you)}</div><b>VS</b><div><small>DEALER</small>${card(r.dealer)}</div></div><p>${{ win: "You win!", lose: "Dealer wins", war: "Tie — half returned" }[r.outcome]}</p>`,
        "lucky-7": (r) => `${card(r.card)}<p>${r.side === "seven" ? "LUCKY 7!" : r.side.toUpperCase() + " 7"}</p>`,
        "teen-patti": (r) => `<div class="x-vs"><div><small>YOU · ${esc(r.you_hand)}</small><div class="x-hand">${r.you.map(card).join("")}</div></div><b>VS</b><div><small>DEALER · ${esc(r.dealer_hand)}</small><div class="x-hand">${r.dealer.map(card).join("")}</div></div></div><p>${{ win: "You win!", lose: "Dealer wins", tie: "Tie — stake returned" }[r.outcome]}</p>`,
        "dice-duel": (r) => `<div class="x-vs"><div><small>YOU</small><span class="x-dice">${r.you.map((d) => DICE[d]).join("")}</span></div><b>VS</b><div><small>HOUSE</small><span class="x-dice">${r.house.map((d) => DICE[d]).join("")}</span></div></div><p>${r.winner === "tie" ? "Tie — stake returned" : r.winner === "you" ? "You roll higher" : "House rolls higher"}</p>`,
        "craps": (r, p) => `<div class="x-rolls">${r.rolls.map((d) => `<span>${DICE[d[0]]}${DICE[d[1]]}<small>${d[0] + d[1]}</small></span>`).join("")}</div><p>${p.bet === "field" ? "Field roll" : r.point ? `Point ${r.point} · ${r.result === "point" ? "made it!" : "seven out"}` : r.result === "natural" ? "Natural!" : "Craps"}</p>`,
    };
    function pick() {
        const sel = groups();
        note(info.note);
        stage.innerHTML = `<div class="x-result" id="res"><div class="x-big">${esc(X.name)}</div><p class="muted">Make your pick and play</p></div>`;
        const go = button("PLAY ✦"); ctl.appendChild(go);
        go.addEventListener("click", async () => {
            const res = await call("play", { amount: C.amount(), params: { ...sel } });
            if (!res) return;
            const r = res.bet.result, out = $("#res");
            out.innerHTML = (RESULT[X.slug] || (() => ""))(r, res.bet.params) +
                `<div class="x-pay ${Number(res.bet.payout) > 0 ? "win" : ""}">${Number(res.bet.payout) > 0 ? `+ ${fmt(res.bet.payout)} ${CUR}` : "No win"}</div>`;
            out.classList.remove("pop"); void out.offsetWidth; out.classList.add("pop");
            finish(res, out);
        });
    }

    // ================================================================== chip tables (mini / american roulette, sic bo)
    function chips() {
        document.body.classList.add("x-chipmode");
        const VAL = [1, 5, 10, 50, 100, 500].map((v) => v * (window.LUMA.scale || 1));
        let chip = VAL[1], bets = {}, history = [];
        ctl.insertAdjacentHTML("beforeend", `<div class="x-group"><div class="lbl"><span>Chip</span><span>Total <b id="tot">0</b></span></div>
            <div class="x-chipset">${VAL.map((v) => `<button type="button" class="x-chip ${v === chip ? "on" : ""}" data-v="${v}">${v}</button>`).join("")}</div></div>`);
        ctl.querySelectorAll(".x-chip").forEach((b) => b.addEventListener("click", () => { chip = Number(b.dataset.v); ctl.querySelectorAll(".x-chip").forEach((x) => x.classList.toggle("on", x === b)); }));
        const row = document.createElement("div"); row.className = "x-row";
        const undo = button("↶ Undo", "btn btn-ghost"), clear = button("Clear", "btn btn-ghost");
        row.append(undo, clear); ctl.appendChild(row);
        const go = button(info.layout === "sicbo" ? "ROLL 🎲" : "SPIN 🎡"); ctl.appendChild(go);
        const red = new Set(info.red || []);
        const col = (n) => (n === 0 || n === 37 ? "green" : red.has(n) ? "red" : "black");
        const sp = (s, l, cls = "", style = "") => `<button type="button" class="x-sp ${cls}" data-s="${s}" style="${style}">${l}<i class="x-on"></i></button>`;
        let board = "";
        if (info.layout === "mini") {
            board = `<div class="x-board mini">${sp("n:0", "0", "green", "grid-row:1/3")}${Array.from({ length: 12 }, (_, i) => { const n = i + 1;
                return sp("n:" + n, n, col(n), `grid-column:${Math.ceil(n / 2) + 1};grid-row:${n % 2 ? 2 : 1}`); }).join("")}</div>
                <div class="x-board out6">${[["low", "1-6"], ["even", "Even"], ["red", "Red"], ["black", "Black"], ["odd", "Odd"], ["high", "7-12"]].map(([s, l]) => sp(s, l, s === "red" || s === "black" ? s : "")).join("")}</div>`;
        } else if (info.layout === "american") {
            board = `<div class="x-board amer">${sp("n:37", "00", "green", "grid-column:1;grid-row:1/3")}${sp("n:0", "0", "green", "grid-column:1;grid-row:3/4")}${Array.from({ length: 36 }, (_, i) => { const n = i + 1;
                return sp("n:" + n, n, col(n), `grid-column:${Math.ceil(n / 3) + 1};grid-row:${3 - ((n - 1) % 3)}`); }).join("")}
                ${[3, 2, 1].map((k, i) => sp("column:" + k, "2:1", "", `grid-column:14;grid-row:${i + 1}`)).join("")}</div>
                <div class="x-board out3">${[1, 2, 3].map((d) => sp("dozen:" + d, ["1st 12", "2nd 12", "3rd 12"][d - 1])).join("")}</div>
                <div class="x-board out6">${[["low", "1-18"], ["even", "Even"], ["red", "Red"], ["black", "Black"], ["odd", "Odd"], ["high", "19-36"]].map(([s, l]) => sp(s, l, s === "red" || s === "black" ? s : "")).join("")}</div>`;
        } else {
            board = `<div class="x-board out5">${[["small", "SMALL<small>4-10 · 1:1</small>"], ["odd", "ODD<small>1:1</small>"], ["any_triple", "ANY TRIPLE<small>30:1</small>"], ["even", "EVEN<small>1:1</small>"], ["big", "BIG<small>11-17 · 1:1</small>"]].map(([s, l]) => sp(s, l)).join("")}</div>
                <div class="x-board totals">${Array.from({ length: 14 }, (_, i) => sp("total:" + (i + 4), `${i + 4}<small>${info.total_pays[i + 4]}:1</small>`)).join("")}</div>
                <div class="x-board out6">${[1, 2, 3, 4, 5, 6].map((d) => sp("single:" + d, `<span class="x-die">${DICE[d]}</span><small>1:1 · 2:1 · 3:1</small>`)).join("")}</div>`;
        }
        stage.innerHTML = `<div class="x-wheel" id="wheel"><div class="x-big" id="num">–</div><div class="muted" id="sub">Place chips, then ${info.layout === "sicbo" ? "roll" : "spin"}</div></div>${board}`;
        const paint = () => {
            stage.querySelectorAll(".x-sp").forEach((b) => { const v = bets[b.dataset.s]; b.querySelector(".x-on").textContent = v ? v : ""; b.classList.toggle("has", !!v); });
            $("#tot").textContent = Object.values(bets).reduce((a, b) => a + b, 0);
        };
        stage.addEventListener("click", (e) => {
            const b = e.target.closest(".x-sp"); if (!b || busy) return;
            history.push({ ...bets }); bets[b.dataset.s] = (bets[b.dataset.s] || 0) + chip; sound.click(); paint();
        });
        undo.addEventListener("click", () => { if (history.length) { bets = history.pop(); paint(); } });
        clear.addEventListener("click", () => { history.push({ ...bets }); bets = {}; paint(); });
        go.addEventListener("click", async () => {
            if (!Object.keys(bets).length) { window.Luma.toast("Place at least one chip", "error"); return; }
            stage.querySelectorAll(".x-sp.win").forEach((b) => b.classList.remove("win"));
            const res = await call("play", { params: { chips: bets } });
            if (!res) return;
            const r = res.bet.result, num = $("#num");
            let winners = [];
            if (info.layout === "sicbo") {
                num.innerHTML = `<span class="x-dice">${r.dice.map((d) => DICE[d]).join("")}</span> ${r.total}`;
                winners = ["total:" + r.total, ...r.dice.map((d) => "single:" + d)];
                if (r.triple) winners.push("any_triple"); else winners.push(r.total <= 10 ? "small" : "big", r.total % 2 ? "odd" : "even");
            } else {
                const n = r.number;
                num.innerHTML = `<span class="x-ball ${r.color}">${r.label || n}</span>`;
                winners = ["n:" + n];
                if (n !== 0 && n !== 37) {
                    winners.push(r.color, n % 2 ? "odd" : "even");
                    if (info.layout === "mini") winners.push(n <= 6 ? "low" : "high");
                    else winners.push(n <= 18 ? "low" : "high", "dozen:" + (Math.floor((n - 1) / 12) + 1), "column:" + ((n - 1) % 3 + 1));
                }
            }
            winners.forEach((s) => { const b = stage.querySelector(`.x-sp[data-s="${s}"]`); if (b) b.classList.add("win"); });
            $("#sub").innerHTML = Number(res.bet.payout) > 0 ? `You win <b>${fmt(res.bet.payout)} ${CUR}</b>` : "No win this time";
            finish(res, $("#wheel"));
        });
        paint();
    }

    // ================================================================== keno / lotto
    function keno() {
        let picks = new Set();
        stage.innerHTML = `<div class="x-keno n${info.n}">${Array.from({ length: info.n }, (_, i) => `<button type="button" class="x-k" data-n="${i + 1}">${i + 1}</button>`).join("")}</div>
            <div class="x-win" id="winLine">Pick up to ${info.max} numbers</div><div class="x-paytab" id="paytab"></div>`;
        const row = document.createElement("div"); row.className = "x-row";
        const rnd = button("🎲 Random", "btn btn-ghost"), clr = button("Clear", "btn btn-ghost");
        row.append(rnd, clr); ctl.appendChild(row);
        const go = button(`DRAW ${info.drawn} 🎱`); ctl.appendChild(go);
        const paint = () => {
            stage.querySelectorAll(".x-k").forEach((b) => b.classList.toggle("on", picks.has(Number(b.dataset.n))));
            const t = info.tables[String(picks.size)];
            $("#paytab").innerHTML = t ? t.map((m, h) => m > 0 ? `<span>${h} hit${h === 1 ? "" : "s"} <b>${xm(m)}</b></span>` : "").join("") : "";
        };
        const reset = () => stage.querySelectorAll(".x-k").forEach((b) => b.classList.remove("drawn", "hit"));
        stage.addEventListener("click", (e) => {
            const b = e.target.closest(".x-k"); if (!b || busy) return;
            reset(); const n = Number(b.dataset.n);
            if (picks.has(n)) picks.delete(n); else if (picks.size < info.max) picks.add(n);
            paint();
        });
        rnd.addEventListener("click", () => { reset(); picks = new Set(); const want = Math.max(picks.size, Math.min(info.max, 5));
            while (picks.size < want) picks.add(1 + Math.floor(Math.random() * info.n)); paint(); });
        clr.addEventListener("click", () => { reset(); picks = new Set(); paint(); });
        go.addEventListener("click", async () => {
            if (!picks.size) { window.Luma.toast("Pick at least one number", "error"); return; }
            reset();
            const res = await call("play", { amount: C.amount(), params: { picks: [...picks] } });
            if (!res) return;
            const { drawn, hits } = res.bet.result;
            for (const n of drawn) {
                await new Promise((ok) => setTimeout(ok, 90));
                const b = stage.querySelector(`.x-k[data-n="${n}"]`); b.classList.add(hits.includes(n) ? "hit" : "drawn"); sound.tick();
            }
            $("#winLine").innerHTML = `${hits.length} hit${hits.length === 1 ? "" : "s"} · ${Number(res.bet.payout) > 0 ? `won <b>${fmt(res.bet.payout)} ${CUR}</b>` : "no win"}`;
            finish(res, $("#winLine"));
        });
        paint();
    }

    // ================================================================== races
    function race() {
        let runner = 0;
        const R = info.runners;
        stage.innerHTML = `<div class="x-track" id="track">${R.map((n, i) => `<div class="x-lane" data-i="${i}"><div class="x-lane-head"><b>${i + 1}. ${esc(n)}</b><em>${info.odds[i]}x</em></div>
            <div class="x-lane-run"><span class="x-runner">${X.slug === "dog-sprint" ? "🐕" : "🏇"}</span><i class="x-finish"></i></div></div>`).join("")}</div>
            <div class="x-win" id="winLine">Pick a runner</div>`;
        ctl.insertAdjacentHTML("beforeend", `<div class="x-group"><div class="lbl"><span>Your pick</span></div><div class="x-opts list">${R.map((n, i) =>
            `<button type="button" data-v="${i}" class="${i === 0 ? "on" : ""}"><b>${i + 1}. ${esc(n)}</b><small>${info.odds[i]}x</small></button>`).join("")}</div></div>`);
        ctl.querySelectorAll(".x-opts button").forEach((b) => b.addEventListener("click", () => { if (busy) return; runner = Number(b.dataset.v); ctl.querySelectorAll(".x-opts button").forEach((x) => x.classList.toggle("on", x === b)); }));
        const go = button("START RACE 🏁"); ctl.appendChild(go);
        go.addEventListener("click", async () => {
            stage.classList.remove("racing");
            stage.querySelectorAll(".x-lane").forEach((l) => { l.classList.remove("first", "mine"); l.style.setProperty("--p", 0); });
            void stage.offsetWidth;
            const res = await call("play", { amount: C.amount(), params: { runner } });
            if (!res) return;
            const order = res.bet.result.order;
            stage.querySelector(`.x-lane[data-i="${runner}"]`).classList.add("mine");
            order.forEach((i, place) => { const l = stage.querySelector(`.x-lane[data-i="${i}"]`); l.style.setProperty("--p", 1 - place * 0.06); l.style.setProperty("--d", (1.4 + place * 0.12) + "s"); });
            stage.classList.add("racing");
            setTimeout(() => {
                const w = res.bet.result.winner;
                stage.querySelector(`.x-lane[data-i="${w}"]`).classList.add("first");
                $("#winLine").innerHTML = `${esc(R[w])} wins! ${Number(res.bet.payout) > 0 ? `You won <b>${fmt(res.bet.payout)} ${CUR}</b>` : ""}`;
                finish(res, $("#track"));
            }, 2200);
        });
    }

    // ================================================================== step games: shared start / cash out
    function stepper(render, opts = {}) {
        const sel = groups((s) => render(null, s));
        note(info.note);
        const start = button(opts.startLabel || "START ✦"), cash = button("CASH OUT", "btn btn-magic btn-block x-cash");
        cash.hidden = true;
        ctl.append(start, cash);
        let bet = null;
        const show = (b, balance) => {
            bet = b; render(b, sel);
            const active = b && b.status === "active";
            start.hidden = active; cash.hidden = !active || opts.noCashout;
            ctl.querySelectorAll(".x-opts button").forEach((x) => { x.disabled = active; });
            if (active) cash.innerHTML = `CASH OUT <b>${fmt(Number(b.amount) * Number(b.multiplier))} ${CUR}</b> <small>${xm(b.multiplier)}</small>`;
            if (b && b.status !== "active" && balance !== undefined) finish({ bet: b, balance }, stage);
        };
        start.addEventListener("click", async () => {
            const res = await call("start", { amount: C.amount(), params: { ...sel } });
            if (res) { window.Luma.setBalance(res.balance); show(res.bet); }
        });
        cash.addEventListener("click", async () => { const res = await call("cashout", {}); if (res) show(res.bet, res.balance); });
        const act = async (action, data) => {
            if (!bet || bet.status !== "active") return;
            const res = await call("act", { action, data });
            if (res) { show(res.bet, res.bet.status === "active" ? undefined : res.balance); sound[res.bet.status === "lost" ? "boom" : "gem"](); }
        };
        C.play(url("state")).then((r) => { if (r && r.bet) show(r.bet); else render(null, sel); }).catch(() => render(null, sel));
        return { act, sel: () => sel };
    }

    function tower() {
        const s = stepper((b, sel) => {
            const mode = b ? b.params.mode : sel.mode, cols = info.cols[mode], table = info.tables[mode];
            const r = b ? b.result : { picks: [], bombs: [], step: 0 }, active = b && b.status === "active";
            let html = `<div class="x-tower c${cols}">`;
            for (let lvl = info.levels - 1; lvl >= 0; lvl--) {
                const cur = active && lvl === r.step, bombs = r.bombs[lvl] || [];
                html += `<div class="x-floor ${cur ? "cur" : ""} ${lvl < r.step ? "done" : ""}"><em>${xm(table[lvl])}</em>${Array.from({ length: cols }, (_, c) => {
                    const picked = r.picks[lvl] === c, bomb = bombs.includes(c);
                    const face = bomb && (picked || !active) ? "💥" : picked ? "💎" : "";
                    return `<button type="button" class="x-tile ${picked ? "picked" : ""} ${bomb && face ? "bomb" : ""}" data-c="${c}" ${cur ? "" : "disabled"}>${face}</button>`; }).join("")}</div>`;
            }
            stage.innerHTML = html + `</div>`;
        });
        stage.addEventListener("click", (e) => { const t = e.target.closest(".x-tile"); if (t && !t.disabled) s.act("pick", { col: Number(t.dataset.c) }); });
    }

    function chicken() {
        const s = stepper((b, sel) => {
            const mode = b ? b.params.mode : sel.mode, table = info.tables[mode];
            const r = b ? b.result : { step: 0, deadly: [] }, active = b && b.status === "active";
            stage.innerHTML = `<div class="x-road">${Array.from({ length: info.lanes }, (_, i) => {
                const crash = r.hit === i, passed = i < r.step, car = !active && b && r.deadly.includes(i);
                return `<div class="x-lane2 ${passed ? "passed" : ""} ${i === r.step && active ? "next" : ""} ${crash ? "crash" : ""}">
                    <span>${crash ? "💥" : passed && i === r.step - 1 && active ? "🐔" : car ? "🚗" : passed ? "✓" : ""}</span><em>${xm(table[i])}</em></div>`; }).join("")}</div>
                <div class="x-win">${!b ? "Pick a difficulty and start" : active ? (r.step ? `Lane ${r.step} crossed` : "Ready to cross") : b.status === "won" ? (r.step === info.lanes ? "Made it all the way! 🐔" : `Cashed out after ${r.step} lane${r.step === 1 ? "" : "s"}`) : "Splat — try again"}</div>`;
            go.hidden = !active;
        });
        const go = button("CROSS NEXT LANE 🐔", "btn btn-gold btn-block x-step"); go.hidden = true;
        ctl.insertBefore(go, ctl.querySelector(".x-cash"));
        go.addEventListener("click", () => s.act("go", {}));
    }

    function penalty() {
        const s = stepper((b) => {
            const r = b ? b.result : { shots: [], keeper: [], step: 0 }, active = b && b.status === "active";
            const last = r.shots.length - 1;
            stage.innerHTML = `<div class="x-goal">${Array.from({ length: info.zones }, (_, z) => {
                const shot = r.shots[last] === z, keeper = r.keeper[last] === z;
                return `<button type="button" class="x-zone ${shot ? "shot" : ""} ${keeper ? "keeper" : ""}" data-z="${z}" ${active ? "" : "disabled"}>${keeper ? "🧤" : shot ? "⚽" : ""}</button>`; }).join("")}</div>
                <div class="x-kicks">${info.table.map((m, i) => `<span class="${i < r.step ? "scored" : ""} ${b && b.status === "lost" && i === r.step ? "saved" : ""}">${xm(m)}</span>`).join("")}</div>
                <div class="x-win">${!b ? "Start, then pick where to shoot" : active ? "Pick a spot!" : b.status === "won" ? (r.step === info.table.length ? "Perfect five! ⚽" : `Cashed out after ${r.step} goal${r.step === 1 ? "" : "s"}`) : "Saved!"}</div>`;
        });
        stage.addEventListener("click", (e) => { const z = e.target.closest(".x-zone"); if (z && !z.disabled) s.act("shoot", { zone: Number(z.dataset.z) }); });
    }

    function hilo() {
        const s = stepper((b) => {
            if (!b) { stage.innerHTML = `<div class="x-result"><div class="x-big">Hi-Lo</div><p class="muted">Start to draw the first card</p></div>`; hi.hidden = lo.hidden = skip.hidden = true; return; }
            const r = b.result, active = b.status === "active";
            stage.innerHTML = `<div class="x-hilo"><div class="x-hand">${r.cards.slice(-6).map(card).join("")}</div>
                <div class="x-win">${active ? `Next: higher-or-same ${r.chance.higher}% · lower-or-same ${r.chance.lower}%` : b.status === "won" ? "Cashed out!" : "Wrong guess"}</div></div>`;
            [hi, lo, skip].forEach((x) => { x.hidden = !active; });
            if (active) { hi.innerHTML = `⬆ Higher <small>${xm(r.next.higher)}</small>`; lo.innerHTML = `⬇ Lower <small>${xm(r.next.lower)}</small>`; }
        });
        const row = document.createElement("div"); row.className = "x-row";
        const hi = button("⬆ Higher", "btn btn-gold"), lo = button("⬇ Lower", "btn btn-gold"), skip = button("Skip ⏭", "btn btn-ghost");
        row.append(hi, lo, skip); ctl.insertBefore(row, ctl.querySelector(".x-cash"));
        hi.addEventListener("click", () => s.act("higher", {})); lo.addEventListener("click", () => s.act("lower", {})); skip.addEventListener("click", () => s.act("skip", {}));
    }

    function poker() {
        let held = new Set();
        const s = stepper((b) => {
            const r = b ? b.result : null, active = b && b.status === "active";
            if (!active) held = new Set();
            stage.innerHTML = `<div class="x-poker"><div class="x-hand big">${r ? r.hand.map((c, i) => `<button type="button" class="x-pc ${held.has(i) ? "held" : ""}" data-i="${i}" ${active ? "" : "disabled"}>${card(c)}<i>HELD</i></button>`).join("")
                : Array.from({ length: 5 }, () => `<div class="x-pc">${card(null)}</div>`).join("")}</div>
                <div class="x-win">${!b ? "Deal five cards" : active ? `Tap cards to hold${r.hint ? ` · you have ${esc(r.hint)}` : ""}, then draw` : r.hand_name ? `${esc(r.hand_name)} — won ${fmt(b.payout)} ${CUR}` : "No winning hand"}</div>
                <div class="x-paytab">${info.pays.map(([n, m]) => `<span class="${r && !active && r.hand_name === n ? "hit" : ""}">${n} <b>${m}x</b></span>`).join("")}</div></div>`;
            draw.hidden = !active;
        }, { startLabel: "DEAL 🂠", noCashout: true });
        const draw = button("DRAW ✦", "btn btn-gold btn-block x-step"); draw.hidden = true;
        ctl.appendChild(draw);
        stage.addEventListener("click", (e) => { const c = e.target.closest(".x-pc"); if (!c || c.disabled) return; const i = Number(c.dataset.i);
            if (held.has(i)) held.delete(i); else held.add(i); c.classList.toggle("held", held.has(i)); });
        draw.addEventListener("click", () => s.act("draw", { held: [...held] }));
    }

    ({ slot, scratch, limbo, pick, chips, keno, race, ladder: { tower, "chicken-cross": chicken, "penalty-kicks": penalty }[X.slug], hilo, poker }[X.family] || pick)();
})();
