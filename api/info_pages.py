"""Public /tokenomics and /mine-to-own pages, filled from /api/facts."""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from miner_onboarding.leaderboard_service import DEFAULT_WEEKLY_REWARD_CONWAY_SOL

router = APIRouter()

BASE = """<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>__TITLE__</title>
<style>body{background:#0b0e14;color:#e6e6e6;font-family:system-ui,sans-serif;max-width:760px;margin:0 auto;padding:16px;line-height:1.5}
a{color:#14f195}table{width:100%;border-collapse:collapse}td{border-bottom:1px solid #263041;padding:6px;vertical-align:top;overflow-wrap:anywhere}
.warn{border:1px solid #f5a623;padding:10px;border-radius:8px}</style></head><body>
<p><a href="/">Home</a> | <a href="/tokenomics">Tokenomics</a> | <a href="/mine-to-own">Mine-to-own</a> | <a href="/api/facts">Raw facts</a></p>
<h1>__TITLE__</h1>__BODY__<div id="data">Loading live data...</div>
<script>
const box = document.getElementById('data');
function add(tag, text, parent) { const e = document.createElement(tag); e.textContent = text; (parent || box).appendChild(e); return e; }
function section(title, rows) { add('h2', title); const t = add('table', ''); rows.forEach(r => { const tr = add('tr', '', t); add('td', r[0], tr); add('td', String(r[1]), tr); }); }
fetch('/api/facts').then(r => r.json()).then(F => { box.textContent = ''; __JS__ add('p', 'Data updated: ' + F.updated_at_utc); })
  .catch(() => { box.textContent = 'Live data is unavailable right now. Please try again.'; });
</script></body></html>"""

TOKENOMICS_BODY = """<p class="warn">Risk warning: this is a microcap token with low liquidity. It can lose all of its value. Nothing here is financial advice.</p>"""

TOKENOMICS_JS = """
const t = F.token, b = F.burns, l = F.jupiter_locks, m = F.treasury, r = F.revenue_x402;
section('Supply', [['Initial', t.initial_supply], ['Current', t.current_supply], ['Total reduction', b.total_supply_reduction_tokens]]);
section('Burns', [['Itemized', b.itemized_buyback_burn_tokens], ['Not itemized', b.unitemized_supply_reduction_tokens]].concat(b.transactions.map(x => [x.label, x.amount + ' | ' + x.tx])));
section('Locks', [['Total locked', l.total_locked_tokens], ['Schedule', l.unlock_window]].concat(l.escrows.map(e => [e.label, e.locked_tokens + ' | ' + e.vesting_schedule])));
section('Treasury (a balance is not revenue)', [['SOL', m.sol_balance], ['USDC liquidity', m.usdc_balance], ['Token balance', m.conway_sol_balance], ['Read at', m.as_of_utc]]);
section('Revenue', [['Paid orders', r.paid_orders_count], ['USDC', r.accumulated_revenue_usdc], ['Note', 'To date these are operator self-tests']]);
const a = add('a', 'Market pool and liquidity on DexScreener'); a.href = t.dexscreener_url;
"""

MINE_BODY = """<p class="warn">Read before mining: this P2Pool node is run by the operator, and Monero mined through it is paid to the node wallet, not to yours. Rewards are not guaranteed. Electricity costs depend on your hardware and tariff and can exceed anything you receive.</p>
<h2>How to connect</h2><pre style="white-space:pre-wrap">./xmrig -o pool.conwayagent.net:3333 -a rx/0</pre>
<h2>Weekly pool (planned, payouts not active yet)</h2>
<p>Planned: __POOL__ $Conway-Sol per week, split 50% / 30% / 20% between the top three miners. No payout is promised until it is announced with transaction links.</p>
<p><a href="/api/miner/leaderboard">Live leaderboard (JSON)</a></p>"""

MINE_JS = """
const p = F.payment_rails.monero_p2pool;
section('Node', [['Status', p.status], ['Stratum', p.stratum_endpoint], ['Hashrate H/s', p.hashrate_hps], ['Workers connected', p.workers_connected]]);
"""


def _page(title, body, js):
    return HTMLResponse(BASE.replace("__TITLE__", title).replace("__BODY__", body).replace("__JS__", js))


@router.api_route("/tokenomics", methods=["GET", "HEAD"])
def tokenomics():
    res = _page("Tokenomics", TOKENOMICS_BODY, TOKENOMICS_JS)
    res.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return res


@router.api_route("/mine-to-own", methods=["GET", "HEAD"])
def mine_to_own():
    pool = f"{DEFAULT_WEEKLY_REWARD_CONWAY_SOL:,.0f}"
    return _page("Mine-to-own", MINE_BODY.replace("__POOL__", pool), MINE_JS)
