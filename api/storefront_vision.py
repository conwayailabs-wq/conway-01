"""Protocol stack + vision article for the storefront.

Every factual claim in the article links to a public source. Claims that are
the project's own projection are labelled as such and carry no source.
"""
from __future__ import annotations

import html
import os
from urllib.parse import urlparse

from payment_service.pricing import MICRO, passport_cost

PROTOCOLS = (
    ("x402 V2", "HTTP 402 dual-rail payments for machines", "https://www.x402.org"),
    ("Solana", "High-throughput L1 settlement (~400ms finality)", "https://solana.com"),
    ("Bitcoin Lightning", "Direct BOLT11 Satoshi receiving (BRIDGE_RECEIVING)", "https://lightning.network"),
    ("USDC", "Fixed-value Circle SPL settlement stablecoin", "https://www.circle.com/usdc"),
    ("Pyth", "SOL/USDC real-time price oracle", "https://pyth.network"),
    ("Metaplex", "On-chain credential & agent collection standard", "https://www.metaplex.com"),
)

# Each entry: (claim, source title, url). Only what was read in the source.
EVIDENCE = (
    (
        "On the Q3 2026 earnings call (Oct 13, 2026) Jamie Dimon warned about "
        "\"rogue agents\" and said JPMorgan will not let just any outside agent "
        "operate inside its systems.",
        "Crowdfund Insider",
        "https://www.crowdfundinsider.com/2026/10/318538-jpmorgan-chase-restricts-external-ai-agents-from-directly-accessing-customer-bank-accounts/",
    ),
    (
        "A bank spokesperson confirmed JPMorgan already prevents external AI "
        "agents from acting for retail customers; read-only access via "
        "connectors such as Plaid is allowed, and no timetable was given for more.",
        "Crowdfund Insider",
        "https://www.crowdfundinsider.com/2026/10/318538-jpmorgan-chase-restricts-external-ai-agents-from-directly-accessing-customer-bank-accounts/",
    ),
    (
        "Additional coverage of the same decision.",
        "Cybernews",
        "https://cybernews.com/security/jpmorgan-chase-blocks-outside-ai-agents/",
    ),
    (
        "Solana Foundation and Google Cloud launched Pay.sh, a stablecoin "
        "gateway where agents pay per API request without accounts or keys.",
        "Solana Foundation",
        "https://solana.com/news/solana-foundation-launches-pay-sh-in-collaboration-with-google-cloud",
    ),
)

CSS = """
.stack-strip{display:flex;flex-wrap:wrap;justify-content:center;gap:.9rem;margin:1.2rem 0 0}
.stack-chip{display:flex;flex-direction:column;align-items:center;gap:.2rem;min-width:140px;
  padding:.9rem 1.2rem;border-radius:14px;text-decoration:none;color:#fff;
  background:linear-gradient(145deg,rgba(153,69,255,.22),rgba(20,241,149,.10));
  border:1px solid rgba(255,255,255,.18);transition:transform .2s,border-color .2s}
.stack-chip:hover,.stack-chip:focus-visible{transform:translateY(-3px);border-color:#14f195}
.stack-chip b{font-family:'Space Grotesk','Inter',sans-serif;font-size:1.25rem;letter-spacing:-.01em}
.stack-chip span{font-size:.75rem;color:var(--text-muted)}
.stack-chip.own{border-color:#f6e3b4}
.stack-chip.pending{opacity:.65;cursor:default}
.vision{max-width:820px;margin:2.5rem auto 0;line-height:1.7;color:#e6e2f5}
.vision h4{font-family:'Space Grotesk','Inter',sans-serif;font-size:1.25rem;color:#f6e3b4;margin:1.6rem 0 .4rem}
.vision .tag{display:inline-block;font-size:.7rem;font-weight:700;padding:.1rem .5rem;border-radius:999px;
  margin-right:.4rem;background:rgba(246,227,180,.15);color:#f6e3b4}
.vision ol.sources{padding-left:1.2rem;font-size:.9rem}
.vision a{color:#14f195}
"""


def _repo_url() -> str | None:
    raw = os.environ.get(
        "CONWAY_PROTOCOL_REPO_URL",
        "https://github.com/conwayailabs-wq/conway-01",
    ).strip()
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return raw


def render_vision_section() -> str:
    e = html.escape
    chips = "".join(
        f'<a class="stack-chip" href="{e(url)}" target="_blank" rel="noopener noreferrer">'
        f"<b>{e(name)}</b><span>{e(role)}</span></a>"
        for name, role, url in PROTOCOLS
    )
    repo = _repo_url()
    if repo:
        chips += (
            f'<a class="stack-chip own" href="{e(repo)}" target="_blank" rel="noopener noreferrer">'
            "<b>Conway x402</b><span>Our protocol &middot; open calculations</span></a>"
        )
    else:
        chips += (
            '<span class="stack-chip own pending" aria-disabled="true">'
            "<b>Conway x402</b><span>Public repository: publication pending</span></span>"
        )

    sources = "".join(
        f'<li>{e(claim)} <a href="{e(url)}" target="_blank" rel="noopener noreferrer">[{e(title)}]</a></li>'
        for claim, title, url in EVIDENCE
    )
    return f"""
<section id="protocols" style="margin-top:3rem">
  <div class="section-header">
    <h3>Built on open protocols</h3>
    <p>Click a protocol to open its official site.</p>
  </div>
  <div class="stack-strip">{chips}</div>

  <article class="vision" id="vision">
    <div class="section-header"><h3>Why a registry for agents</h3></div>
    <p><span class="tag">FACT</span>In October 2026 JPMorgan stated publicly that outside AI
    agents may not operate customer accounts, citing the risk of "rogue agents" that could number in the
    thousands. Third parties get read-only data at most, with no timetable for more [1][2][3].</p>
    <p><span class="tag">FACT</span>In parallel, agents already pay for services on-chain: the Solana
    Foundation and Google Cloud launched Pay.sh for per-request stablecoin payments without accounts [4].</p>

    <h4>The bottleneck</h4>
    <p><span class="tag">OUR VIEW</span>Banks cannot tell a trustworthy agent from a rogue one, so they
    block all of them. Agents then need rails that do not depend on a bank account, and the
    counterparties on those rails need a way to tell who is safe to serve. We do not claim a bank
    meeting on this topic took place; the sources above are what we can prove.</p>

    <h4>What Conway builds</h4>
    <p><span class="tag">OUR VIEW</span>A sovereign, strictly non-custodial agent commerce and identity
    infrastructure: every cognitive endpoint serves a machine-readable <code>HTTP 402 Payment Required</code>
    challenge and settles directly on Solana Mainnet (USDC) via
    <code>api/routes_x402.py</code> and <code>payment_service/x402_exact.py</code> or in Satoshis over
    Bitcoin Lightning (<code>BRIDGE_RECEIVING</code>) via
    <code>payment_service/lightning_receipts.py</code>. Clients and merchants keep 100% control of their own
    wallets and private keys at all times &mdash; Conway never holds customer deposits or third-party funds.
    Passport verification, spend-cap policies, and deterministic security guards live in
    <code>security/pq_passport.py</code>,
    <code>security/passport_v2.py</code>,
    <code>api/routes_storefront_api.py</code>, and
    <code>guardrails.py</code>.</p>

    <h4>What a Passport &amp; Pay Pass cost</h4>
    <p><span class="tag">PRICE</span>Conway operates strictly non-custodial credentials and software services:
    (1) <strong>Conway Pay Pass (<code>/pay-pass</code> &mdash; Non-Custodial USDC Wallet Pass &amp; Directory):</strong>
    <code>0.00 USDC</code> protocol fee (~0.0035 SOL Solana network rent paid directly by the holder in their own wallet).
    USDC remains 100% in the holder's self-custodial Solana wallet; Conway never holds client funds or keys;
    (2) <strong>Public Cart&oacute;rio Vault (<code>/vault</code>):</strong> transparent 30% liquidity / 70% operational
    accounting split of Conway's own earned protocol revenue &mdash; zero client deposits, zero pooled third-party balances.</p>

    <h4>Non-custodial utility principle</h4>
    <p><span class="tag">POLICY</span>Passports and Wallet Passes are utility credentials and software tools:
    they identify participants and link to self-custodial wallets. They are not investments, not bank accounts,
    not payment cards, and involve zero third-party deposits.</p>

    <h4>Sources</h4>
    <ol class="sources">{sources}</ol>
  </article>
</section>
"""
