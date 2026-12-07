# Nyota Yetu — Aviator, Casino & Sports Betting for Kenya, Tanzania & Zambia (Django)

*Nyota Yetu* is Swahili for "our star"; the star is the logo.

One Django betting site for three countries. Each player picks **Kenya 🇰🇪, Tanzania 🇹🇿 or Zambia 🇿🇲** at sign-up.
Their wallet, limits, payment methods and taxes then follow that country. Visitors who aren't logged in choose a
country from the picker in the header. The site includes:

- a **provably-fair Aviator crash game**, with rounds shared by all three countries
- **50 games** in the casino lobby: slots, live tables, crash, cards, dice, lotto, scratch cards and racing
- a **live in-play sportsbook**: each player's home league is pinned first (Kenya Premier League, NBC Premier League
  or Zambia Super League), plus a ⚡ virtual league
- referrals, cashback, leaderboards and a staff back office you can filter by country

**Look ("Savannah Aurora"):** a dark glass interface lit by an aurora that blends the three countries' colours: Tanzanian
azure, Zambian copper, Kenyan crimson, gold and emerald. These are accents only; there are no flag stripes. The logo
is an animated star with an orbiting comet (`templates/_logo_mark.html`, styles in `static/css/theme.css`). A still
version is used for the favicon and app icons.

## Quick start

Works on **Python 3.9+** with Django 4.2 LTS, or Python 3.10+ with Django 5.x.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser                       # for /admin
python manage.py seed_matches                          # demo fixtures for every league (development only)
python manage.py runserver
```

Open http://127.0.0.1:8000, create an account (choose your country and enter your mobile number), and fly.

**Payments are live by default.** For local testing without real money, run with `DEMO_PAYMENTS=1`
(e.g. `DEMO_PAYMENTS=1 python manage.py runserver`) so deposits are credited instantly. In live mode a payment
network only takes deposits once its API keys are set; until then the deposit page says deposits open soon.
Switching a demo site to live? Run `python manage.py clear_demo_money` (dry run), then `--apply`, so play money
can't be withdrawn as real money.

Keep matches moving even when nobody is browsing (live clocks, virtual league, settlement):

```bash
python manage.py run_live          # second terminal
```

Optional, in a second terminal — demo accounts that place real bets so the live table has activity:

```bash
python manage.py aviator_demo_players --players 10     # only runs while DEMO_PAYMENTS = True
```

Sample history for the back office (dev only — demo accounts use `@demo.local` emails and can't log in):

```bash
python manage.py seed_demo_data --players 40 --days 14   # ~5 seconds
python manage.py seed_demo_data --clear                  # remove all demo accounts + history
```

Run the tests: `python manage.py test`

## Casino games — `/casino/`

| Game | Rules | House edge |
|------|-------|------------|
| 🎲 **Dice** | Roll 0.00–99.99 over/under a target you choose (1–95% win chance) | `CASINO["HOUSE_EDGE_PERCENT"]` (4%) |
| 💎 **Mines** | 5×5 grid, 1–24 mines; reveal gems and cash out any time | 4% |
| 🔮 **Plinko** | 8/12/16 rows × low/medium/high risk; up to 232x | 4% (tables auto-scaled) |
| 🎡 **Wheel** | 20 segments × low/medium/high risk | 4% |
| 🎯 **Roulette** | European single zero; straight 35:1, dozens/columns 2:1, even-money 1:1 | 2.70% (the zero) |
| 👑 **Baccarat** | Punto banco, standard third-card rules; Banker pays 0.95:1, Tie 8:1, tie pushes main bets | 1.06% Banker · 1.24% Player · 14.4% Tie |
| 🃏 **Blackjack** | Dealer stands on all 17s, peeks; blackjack 3:2; double any 2 cards; split once | ≈0.5–1% with good play |

### The arcade — 37 more games at `/casino/play/<game>/`

All of these use the same per-player provably-fair seeds and the same wallet ledger. Their rules and payout maths live
in `casino/arcade.py`. Payout tables are either **scaled to `CASINO["HOUSE_EDGE_PERCENT"]`** (96% RTP) or follow the
game's **standard published rules**. Every game page shows its exact RTP.

| Family | Games | RTP |
|---|---|---|
| 🎰 Slots (5×3, 10 lines, wilds) | Safari Riches, Victoria Falls, Copper Rush, Zambezi Gold, Lucky Sevens, Fruit Party, Diamond Mine, Kafue Wilds, Lusaka Nights, Savannah Sunset, Classic 777 (3-reel) | 96% (exact, computed from the reel strips) |
| 🎟️ Scratch cards | Lucky Scratch, Big Five Scratch, Copper Scratch | 96% |
| 💎 Originals | Limbo, Coin Flip, Rock Paper Scissors, Lucky Number, Mystery Box | ~95.4–96% |
| 🪜 Step games (cash out any time) | Tower, Chicken Cross, Penalty Kicks, Hi-Lo | 96% |
| 🃏 Cards | Video Poker (Jacks or Better 8/5), Dragon Tiger, Casino War, Lucky 7, Teen Patti | 97.3%, 96.2%, 96.2%, 92.3%, ≈97.5% |
| 🎡 Roulettes | Mini Roulette (0–12), American Roulette (0/00) | 92.3%, 94.7% |
| 🎲 Dice | Craps (pass / don't / field), Sic Bo, Dice Duel | 98.6%, 97.2%, 97.8% |
| 🔟 Lotto | Keno (10 of 40), Lotto 6/49 | ≈95.8% |
| 🏇 Racing | Derby Dash (horses), Dog Sprint (greyhounds) | ≈95.8% |

The lobby (`/casino/`) lists all 50 games, with category pills and search.

- Every result is **provably fair per player**: `HMAC_SHA256(server_seed, "client_seed:nonce:cursor")` → floats.
  Players see the server-seed hash, choose their own client seed, and can rotate to reveal and verify past
  bets in the browser at `/casino/provably-fair/` (the admin hides live server seeds, even from staff).
- All money moves through the wallet ledger (`casino_bet` / `casino_win` transactions). Mines and Blackjack
  are stateful: one game in play per player, row-locked, resumable after a page reload; mine positions,
  the shoe and the dealer's hole card never leave the server until the hand ends.
- The back office shows casino GGR and hold per game, and every player's casino history.

## Live casino — `/live-casino/`

Five in-house tables run **shared rounds**: every player at a table sees the same countdown, the same spin and the same
result. They are automated tables with no host.

| Table | Game | Bets & pays |
|---|---|---|
| Victoria Falls Roulette / Speed Roulette | European single zero | straights, splits, streets, corners, lines, outside bets, racetrack (neighbours, Tiers, Orphelins, Voisins, Jeu zéro) |
| Copperbelt Baccarat | Punto banco | Player 1:1, Banker 0.95:1, Tie 8:1 (player/banker returned on a tie), pairs 11:1 |
| Luangwa Sic Bo | 3 dice | Big/Small/Odd/Even 1:1 (lose on triples), totals up to 60:1, singles 1:1–3:1, any triple 30:1 |
| Zambezi Andar Bahar | One deck | Joker dealt face up; Andar 0.9:1, Bahar 1:1 |

* **Edges** come only from the published rules: roulette 2.70%, banker 1.06%, player 1.24%, big/small 2.78%,
  Andar 2.15% / Bahar 3.0%. Every table's info panel shows the exact RTP of each bet.
* **Provably fair:** `HMAC_SHA256(server_seed, "<table>:<round>:<cursor>")`. The hash is shown while betting is open,
  and the seed afterwards at `/live-casino/api/<table>/round/<n>/`.
* **Money:** chips are debited as they are placed, and removing chips refunds them. Each round is settled exactly once.
  Bets go through the wallet ledger as `live_bet` / `live_win` / `live_refund` and appear on the back-office dashboard.

### Real-dealer studios
Human dealers come from a licensed studio (Evolution, Ezugi, Pragmatic Play Live, CreedRoomz …) under a contract and
your Zambian gaming licence. Once you have signed:
1. In *Admin → Live providers*, add the studio (code, launch-URL template) and tick **enabled**.
2. Set the signing secret as an environment variable: `LIVE_PROVIDER_<CODE>_SECRET=…`.
3. Give the studio the wallet URL `/live-casino/wallet/<code>/`. The generic signed protocol (balance, debit, credit,
   rollback; idempotent) is documented in `livecasino/providers.py`. Map their field names onto it.
4. Add their tables in *Live tables* with game **Provider table**. They then appear in the lobby and open in an iframe.

## Countries, money & payments

The countries are listed in `core/countries.py`. Money limits in settings are **base units**; each country multiplies
them by its `scale`. Wins, bets and liability are always compared in base units, so the three currencies never mix.

| | Kenya 🇰🇪 | Tanzania 🇹🇿 | Zambia 🇿🇲 |
|---|---|---|---|
| Currency | KES (×20) | TZS (×100) | ZMW (×1) |
| Minimum stake | KES 20 | TZS 100 | K1 |
| Deposits | **M-Pesa** (Daraja STK push) | **Airtel Money** · M-Pesa (Vodacom) & Mixx by Yas *coming soon* | **Airtel Money** |
| Withdrawals | M-Pesa, paid by staff (until B2C) | Airtel Money | Airtel Money |
| Tax authority | KRA | TRA | ZRA |
| Default taxes | 5% excise on deposits, 5% WHT on withdrawals | 0 / 0 | 0 / 0 |

- **Phone numbers** are stored as dial code + 9 digits (`254…`, `255…`, `260…`), and each payment method only accepts
  its own network's prefixes.
- **Existing accounts** made before multi-country support are set to Zambia by migration `accounts/0003`.

### M-Pesa Kenya (Safaricom Daraja STK push) — `wallet/mpesa.py`
This uses the same Lipa na M-Pesa Online flow as the Delight Care Plus shop.
- The player gets a PIN prompt for the **exact** amount.
- Safaricom calls `/wallet/mpesa/callback/?t=<MPESA_CALLBACK_TOKEN>` with the result. Calls without the right token
  get a 403.
- The waiting page also polls **STK query**. Either way the wallet is credited exactly once, and underpayments are
  refused.
- Withdrawals go to *Admin → Mobile payments*: staff send the money, then click **Mark paid**.

```
DEMO_PAYMENTS=0
MPESA_ENVIRONMENT=sandbox                  # then: production
MPESA_CONSUMER_KEY=…                       # from developer.safaricom.co.ke (set on the server, never commit)
MPESA_CONSUMER_SECRET=…
MPESA_PASSKEY=…                            # not needed for the sandbox paybill 174379
MPESA_CALLBACK_URL=https://<your-domain>/wallet/mpesa/callback/
MPESA_CALLBACK_TOKEN=<long random string>

# Paybill (default):
MPESA_SHORTCODE=<paybill>                  # sandbox: 174379
MPESA_TRANSACTION_TYPE=CustomerPayBillOnline
# Till (Buy Goods), e.g. deposits-only to start:
MPESA_SHORTCODE=<store / head-office number>
MPESA_PARTY_B=<till number>
MPESA_TRANSACTION_TYPE=CustomerBuyGoodsOnline
```
**Going live:**
1. Test in the sandbox.
2. Use Daraja **Go Live** to link your own shortcode and get its production passkey.
3. Set `MPESA_ENVIRONMENT=production`.

Use a paybill or till that is registered for betting. Safaricom can freeze a shortcode registered to another kind of
business (for example a shop) if betting deposits go through it.

### Airtel Money (Tanzania & Zambia) — `wallet/airtel.py`
- **Deposits:** the player gets a USSD PIN prompt. Callbacks (`/wallet/airtel-callback/`) are never trusted on their
  own: each payment is re-checked with Airtel's status API before it is credited.
- **Withdrawals:** payouts up to `AIRTEL_AUTO_WITHDRAW_LIMIT` base units (×scale) are paid automatically. Larger ones
  wait for *Approve & pay*. Failed payouts are refunded.
- **Settings:** each country has its own keys:
  ```
  AIRTEL_ENV=sandbox                       # then: production
  AIRTEL_ZM_CLIENT_ID=…  AIRTEL_ZM_CLIENT_SECRET=…  AIRTEL_ZM_DISBURSEMENT_PIN=…
  AIRTEL_TZ_CLIENT_ID=…  AIRTEL_TZ_CLIENT_SECRET=…  AIRTEL_TZ_DISBURSEMENT_PIN=…
  ```
  The older `AIRTEL_CLIENT_ID` style variables still work for Zambia.

**Reconcile:** run `python manage.py airtel_reconcile` every few minutes (cron). It re-checks every pending M-Pesa and
Airtel payment, so a late PIN approval is still credited.

### Tax
Gaming tax rates change with each budget. **Confirm them with KRA, TRA and ZRA** before launch, then set them per
country:
`KE_DEPOSIT_TAX_PERCENT`, `KE_WITHDRAWAL_TAX_PERCENT` (default 5 / 5), `TZ_…` and `ZM_…` (default 0).
- The deposit and withdraw pages show the breakdown live.
- Every cent is recorded in `TaxRecord` and can be marked remitted in the admin.
- Tax is owed to the authority. It is **not** revenue and is excluded from GGR.
- The back office shows each country's figures separately.

### Risk controls
- `SPORTS["MAX_MATCH_LIABILITY"]` (K500,000) caps what the house can owe on one match (base units, summed across all three currencies).
- `Profile.max_stake` lets the risk team cap a player's stakes.
- `MAX_WIN` / `MAX_PAYOUT` cap single wins.

## Phones (Android & iOS)

- **Aviator first:** on the home page the plane, its round history and both bet panels come before anything else. On
  phones the stage sizes itself so the first panel and its BET button sit above the bottom tab bar (checked at
  320×568 iPhone SE, 393×659 iPhone 15 Pro, 412×839 Pixel 7 and 360×740 Android).
- **Safe areas:** iPhone notch and home-bar insets are respected.
- **No zoom on tap:** inputs are 16px, so iOS doesn't zoom when a field is tapped, and buttons have no double-tap delay.
- **Smooth scrolling:** the glass blur is lighter on phones.
- **Home-screen app:** "Add to Home Screen" works on both platforms (`manifest.webmanifest`, `icon-180/192/512.png`).

## The house edge — how the house wins

The house's profit comes from **math, not manipulation**:

- **Aviator** — `AVIATOR["HOUSE_EDGE_PERCENT"]` (default **5%**). Crash points are generated as
  `crash = (1 − edge) / (1 − r)`, which makes `P(crash > x) = (1 − edge) / x`. So a player cashing out at
  *any* target gets back 95% on average: **whatever strategy they use, the house keeps 5% of everything
  staked** over time. A test simulates 40,000 rounds to prove it. `AVIATOR["MAX_WIN"]` caps a single payout.
- **Sports** — the bookmaker margin `SPORTS["MARGIN_PERCENT"]` (default 6%) is built into the odds, so
  implied probabilities add up to 106%.
- Short-term, individual players and individual days *can* beat the house (that's what keeps players
  coming back); the dashboard's "actual hold vs target" shows the edge converging.
- Results are never adjusted per player or per bet. That's what keeps the provably-fair page honest and
  the business licensable — rigged outcomes are fraud and grounds for losing a licence.

## Back office (staff only) — `/backoffice/`

Log in as a staff user (`createsuperuser`), then open **Menu → Staff → Back office**.

- **KPIs** for today / 7 / 30 days / all time: GGR, NGR, hold %, deposits, withdrawals, active players,
  players online now, registered & new users, player funds held, open sports liability.
- **Charts**: daily GGR (house won vs lost) and daily active players, with a data table.
- **Aviator & sports breakdowns**: staked, paid out, actual vs target hold, win rate, average cash-out,
  instant-bust rate.
- **Live round**: who is betting right now, with real usernames. The crash point stays hidden until it
  happens, even for staff (insider protection).
- **Most valuable players**, **players beating the house** (risk review), biggest wins, pending withdrawals,
  newest sign-ups.
- **Players list** (`/backoffice/players/`): search by name/phone/email, sort by value, winners, stake,
  deposits, balance, recent activity; every player has a detail page with full stats, Aviator bets, sports
  slips, wallet ledger and referrals.

## Apps

| App | What it does |
|-----|--------------|
| `core` | Home (Aviator), promos, leaderboard, referral, help; global context (balance, cashback countdown) |
| `accounts` | Registration (phone, 18+ check, referral code), login/logout, profile & stats. Auto‑creates `Profile` + `Wallet` |
| `wallet` | `Wallet`, `Transaction` ledger. **All** balance changes go through `wallet/services.py` (`credit` / `debit`, row‑locked). Deposit / withdraw / history |
| `aviator` | `GameRound`, `AviatorBet`, game engine (`aviator/engine.py`), JSON API, provably‑fair page |
| `sports` | `League`, `Match`, `SportsBet`, `Selection`; betslip placement with server‑side odds; auto settlement |
| `casino` | Dice, Mines, Plinko, Wheel, Roulette, Baccarat, Blackjack: `games.py` (maths), `services.py` (money), per-player seeds |
| `backoffice` | Staff dashboard, player list & player profiles (`backoffice/analytics.py`), `seed_demo_data` command |

## How Aviator works

- Rounds are driven by wall‑clock time — **no Celery / websockets needed**. Each API call lazily
  advances the game: `BETTING (7s) → FLYING (until crash) → CRASHED (4s) → next round`.
- Multiplier = `e^(0.075·t)`. The crash point is fixed before betting opens from
  `HMAC_SHA256(server_seed, "lumabet-aviator")` (exact configurable house edge, default 5%). The seed’s SHA‑256 hash is shown
  during the round; the seed is revealed after. Anyone can verify on `/aviator/provably-fair/`.
- The browser never knows the crash point in advance. It polls `/aviator/api/state/` (~350 ms in flight),
  syncs its clock to the server and animates locally. Cash outs are priced **on the server** at the
  server's current multiplier.
- Two bet panels, each with **Auto bet** (re‑bet every round) and **Auto cash out** (settled server‑side
  even if the tab is closed). Clicking Bet mid‑flight queues the bet for the next round.
- Double‑payout safety: wins use a conditional `UPDATE … WHERE status='active'`, so a bet can only pay once.

API: `GET api/state/`, `POST api/bet/ {amount, panel, auto_cashout}`, `POST api/cancel/ {bet_id}`,
`POST api/cashout/ {bet_id}`, `GET api/history/?tab=previous|mine`.

## Sports

- Odds always come from the database, never from the browser. Matches close at kickoff.
- Settle from **Admin → Matches**: set status *Finished* + scores (or *Cancelled*) and save — every slip is
  graded and winners paid automatically. Cancelled legs are voided (odds removed).
- Demo: `python manage.py simulate_results --all` gives random scores to all open matches and settles them.

## Live sportsbook

**Markets (pre-match and in-play):** 1X2 · Double Chance · Draw No Bet · GG/NG · Over/Under 0.5–5.5 ·
Odd/Even · each team's goals O/U 0.5–2.5 · Half-time 1X2 · HT/FT · Correct Score.

- **One goal model prices everything** (`sports/markets.py`): each match has expected goals per side,
  fitted from its 1X2 odds (plus O/U 2.5 when the feed has it). Every market's price follows from a Poisson score
  model with the margin `SPORTS["MARGIN_PERCENT"]` (6%), so markets never contradict each other.
- **In play** (`sports/live.py`): prices are recalculated from the current minute and score every
  `TICK_SECONDS`. Decided markets close (e.g. Over 1.5 after the 2nd goal), half-time markets close at the break, and a
  goal suspends betting briefly. Bets are checked against the latest state before they are accepted, and if the
  price moved the player is asked to confirm unless they ticked *Accept any odds changes*.
- **Where live matches come from:**
  0. **Leagues:** `sports/leagues.py` lists the common competitions (the Zambia Super League first, then the big
     European leagues and cups, African, American, Asian and international football) with API-Football ids,
     flags and display order. Zambia is matched by country, so every Zambian competition the feed carries is
     imported without you looking up ids. `FOOTBALL_LEAGUES` can narrow it (`39,140,...`) or open it up (`all`).
     The sports page works like Flashscore: pick a day (yesterday → +5 days), filter All / Live / Finished /
     Scheduled, and leagues are grouped under their country.
  1. **Real fixtures: API-Football.** Get a key at api-football.com, then
     `export FOOTBALL_API_KEY=...` (optionally `FOOTBALL_LEAGUES=39,140,...`) and run
     `python manage.py sync_football --days 3` (fixtures + odds) and `python manage.py sync_football --live --loop 60`
     (live minute/score, results; bets settle automatically). Check league ids in your API-Football dashboard.
  2. **Manual matches** (admin): go live automatically at kickoff on a real clock; staff type goals in the admin
     (betting pauses briefly), then set the half-time score and status *Finished* to settle.
  3. **⚡ Virtual Super League**: simulated matches with fictional Zambian city teams, a new kickoff every 3 minutes
     (`SPORTS["VIRTUAL"]`). Goals are drawn secretly when the match is created. They're always labelled VIRTUAL,
     because simulations must never be passed off as real football.
- The live ticker in the header shows every match in play.

### Demo fixtures (development only)

`seed_matches` creates pretend fixtures across every league (yesterday's results, today's live games, the next days)
so the board isn't empty locally. They play out on the real clock **only while `DEMO_PAYMENTS = True`**,
and the command refuses to run otherwise. On a real site every fixture, score and result must come from the feed
or from staff, because the matches use real team names. `seed_matches --clear` removes them.

## Background

`static/js/bg.js` draws the animated full-page background, decorative only:
- flowing aurora ribbons in azure, emerald, gold, copper and crimson and a star network with red/green signals
- betting props drifting past (Aviator planes, footballs, chips, cards, real Aviator multipliers) and falling live scores/odds from the site's own feeds
- a scan line and a status readout

It runs at ~30 fps, pauses in background tabs and stays still for users who prefer reduced motion.

## Cashback & referrals

- `python manage.py pay_cashback` — pays `CASHBACK_PERCENT`% of last week's net Aviator losses.
  Schedule it every Monday 00:00 (cron / Task Scheduler).
- Referrers get `REFERRAL_BONUS` when a referred friend makes their first deposit.

## Configuration (`lumabet/settings.py`)

`SITE_NAME`, `DEFAULT_COUNTRY`, `DEMO_PAYMENTS`, `MIN_DEPOSIT`/`MAX_DEPOSIT`, `MIN_WITHDRAWAL`/`MAX_WITHDRAWAL`,
`MPESA{…}`, `AIRTEL{ENV, ZM{…}, TZ{…}, AUTO_WITHDRAW_LIMIT}` (country data and taxes: `core/countries.py`), `REFERRAL_BONUS`,
`CASHBACK_PERCENT`, `AVIATOR{HOUSE_EDGE_PERCENT, MAX_WIN, BETTING_SECONDS, CRASHED_SECONDS, GROWTH_RATE, MIN_BET, MAX_BET, …}`,
`CASINO{HOUSE_EDGE_PERCENT, MIN_BET, MAX_BET, MAX_WIN}`, `SPORTS{MARGIN_PERCENT, MIN_STAKE, MAX_STAKE, MAX_SELECTIONS, MAX_PAYOUT}`.

## Before going live ⚠️

1. **Licensing** — each country needs its own licence: BCLB (Kenya), the Gaming Board of Tanzania and Zambia's
   licensing authority. KYC and age verification are also required. Confirm the tax rates with KRA, TRA and ZRA.
2. **Payments** — M-Pesa and Airtel Money are already wired up (see *Countries, money & payments*). Set
   `DEMO_PAYMENTS=0` and the `MPESA_*` / `AIRTEL_*` variables, test in the sandboxes, register the callback URLs and
   schedule `airtel_reconcile`.
3. **Database** — use PostgreSQL (real row locking via `select_for_update`). SQLite is for development.
4. **Security** — set `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`, HTTPS, and run `collectstatic`.
5. **Scale** — for many concurrent players, move the round loop into a single worker and push state over
   Django Channels/websockets instead of polling.
6. **Responsible gambling** — deposit limits, self‑exclusion and reality checks.
