"""Mobile-first <1 minute flagship service test page (/try).

Showcases Conway-01's flagship paid service:
  - founder-venture-dossier ($0.50 USDC)
    4-in-1 Sovereign Venture Dossier: Idea Validation + 100-Agent Buyer Panel
    + GTM Positioning Hooks + 12-Month Unit Economics + Notary Attestation.

Uses standard SPL Token TransferChecked (opcode 12) + SPL Memo for Phantom
transaction simulation safety. Never instructs users to bypass wallet warnings.
"""

from __future__ import annotations

import html as _html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["Flagship Try Page"])

_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_DEFAULT_RPC = "https://solana-rpc.publicnode.com"


def _render_try_html() -> str:
    from api.routes_storefront_api import _cartorio_treasury_wallet

    treasury = _html.escape(_cartorio_treasury_wallet())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=5"/>
<title>Conway-01 — Try Venture Dossier ($2.50 USDC, &lt;1 min)</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin:0; font-family:Inter,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
    background:#020617; color:#e2e8f0; line-height:1.5;
  }}
  .wrap {{ max-width:560px; margin:0 auto; padding:18px 14px 56px; }}
  .top {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:12px; font-size:12px; color:#94a3b8; }}
  .top a {{ color:#38bdf8; text-decoration:none; }}
  .pill {{ display:inline-block; background:#064e3b; color:#6ee7b7; border:1px solid #059669; padding:3px 10px; border-radius:999px; font-size:11px; font-weight:700; }}
  .timer {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:8px; color:#a5f3fc; font-size:12px; }}
  h1 {{ margin:6px 0 6px; font-size:22px; color:#f8fafc; line-height:1.25; }}
  .lead {{ color:#cbd5e1; font-size:14px; margin:0 0 16px; }}
  .card {{ background:#0f172a; border:1px solid #1e293b; border-radius:14px; padding:16px; margin-bottom:14px; }}
  .step {{ font-size:11px; text-transform:uppercase; letter-spacing:.07em; color:#38bdf8; font-weight:700; margin-bottom:8px; }}
  label {{ display:block; font-size:12px; color:#94a3b8; margin:10px 0 4px; }}
  input, textarea {{
    width:100%; background:#020617; color:#f8fafc; border:1px solid #334155;
    border-radius:10px; padding:11px 12px; font-size:15px; font-family:inherit;
  }}
  textarea {{ min-height:72px; resize:vertical; }}
  .row {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }}
  button {{
    appearance:none; border:0; border-radius:10px; padding:12px 16px;
    font-size:15px; font-weight:700; cursor:pointer; flex:1; min-width:140px;
  }}
  .btn-primary {{ background:#10b981; color:#022c22; }}
  .btn-primary:disabled {{ opacity:.5; cursor:not-allowed; }}
  .btn-sec {{ background:#1e293b; color:#e2e8f0; border:1px solid #334155; }}
  .btn-ghost {{ background:transparent; color:#38bdf8; border:1px solid #1e3a8a; font-size:13px; padding:8px 12px; }}
  .status {{ font-size:13px; margin-top:10px; padding:10px 12px; border-radius:10px; background:#020617; border:1px solid #1e293b; color:#cbd5e1; word-break:break-word; }}
  .status.ok {{ border-color:#059669; color:#6ee7b7; }}
  .status.err {{ border-color:#dc2626; color:#fca5a5; }}
  pre {{
    margin:10px 0 0; padding:12px; background:#020617; border:1px solid #1e293b;
    border-radius:10px; font-size:12px; color:#a5f3fc; overflow-x:auto; max-height:360px;
  }}
  .foot {{ font-size:12px; color:#64748b; margin-top:16px; }}
  .foot a {{ color:#38bdf8; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div><a href="/">&larr; Home</a> &middot; <a href="/facts">/facts</a> &middot; <a href="/mining">/mining</a></div>
    <div class="timer" id="timer">00.0s</div>
  </div>

  <span class="pill">FLAGSHIP x402 SERVICE &middot; $2.50 USDC</span>
  <h1>Sovereign Venture Dossier in &lt;1 Minute</h1>
  <p class="lead">
    4-in-1 deterministic assessment: <strong>Idea Validation</strong> + <strong>100-Agent Buyer Panel</strong> +
    <strong>GTM Hooks</strong> + <strong>12-Month Unit Economics</strong> + <strong>Notary Stamp</strong>.
    Paid on Solana Mainnet via standard SPL <code>TransferChecked</code> ($2.50 USDC).
  </p>

  <div class="card">
    <div class="step">Step 1 &mdash; Your Idea (10 sec)</div>
    <button type="button" class="btn-ghost" id="btnPreset">Fill Example Startup</button>
    <label for="idea">Startup Idea *</label>
    <textarea id="idea" placeholder="e.g. Pay-per-call x402 API gateway for Solana AI agents"></textarea>
    <label for="customer">Target Customer</label>
    <input id="customer" type="text" placeholder="e.g. Autonomous AI agent builders on Solana"/>
    <label for="solution">Proposed Solution</label>
    <input id="solution" type="text" placeholder="e.g. Zero-API-key USDC micropayments with instant receipts"/>
  </div>

  <div class="card">
    <div class="step">Step 2 &mdash; Free HTTP 402 Check or Pay $2.50 USDC</div>
    <div class="row">
      <button type="button" class="btn-sec" id="btnQuote">Test HTTP 402 (Free)</button>
      <button type="button" class="btn-primary" id="btnPay">Pay $2.50 USDC &amp; Run</button>
    </div>
    <div id="statusBox" class="status">Ready. Tap <strong>Test HTTP 402 (Free)</strong> to verify the live quote, or <strong>Pay $2.50 USDC &amp; Run</strong> with Phantom.</div>

    <details style="margin-top:12px;font-size:13px;color:#94a3b8">
      <summary style="cursor:pointer;color:#38bdf8">Already paid? Paste Solana tx signature</summary>
      <label for="manualSig">Solana Transaction Signature</label>
      <input id="manualSig" type="text" placeholder="Paste base58 signature..."/>
      <div class="row">
        <button type="button" class="btn-sec" id="btnRunSig">Verify Signature &amp; Deliver</button>
      </div>
    </details>
  </div>

  <div class="card" id="resultCard" style="display:none">
    <div class="step">Step 3 &mdash; Verified Output &amp; Notary Stamp</div>
    <pre id="resultOut"></pre>
  </div>

  <div class="foot">
    Treasury: <code>{treasury}</code> &middot; Service ID: <code>founder-venture-dossier</code><br/>
    Single Source of Truth: <a href="/facts">conwayagent.net/facts</a>. Automated deterministic intelligence tool; not financial or legal advice.
  </div>
</div>

<script src="https://unpkg.com/@solana/web3.js@1.95.3/lib/index.iife.min.js"></script>
<script>
(function() {{
  const SERVICE_ID = "founder-venture-dossier";
  const USDC_MINT = "{_USDC_MINT}";
  const USDC_DECIMALS = 6;
  const AMOUNT_RAW = 2500000n; // $2.50 USDC
  const TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA";
  const ATA_PROGRAM_ID = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL";
  const MEMO_PROGRAM_ID = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr";
  const RPC_URL = "{_DEFAULT_RPC}";

  let startMs = null;
  let timerHandle = null;
  let activeQuote = null;

  const $ = (id) => document.getElementById(id);
  function startTimer() {{
    if (startMs !== null) return;
    startMs = performance.now();
    timerHandle = setInterval(() => {{
      const s = ((performance.now() - startMs) / 1000).toFixed(1);
      $("timer").textContent = s.padStart(4, "0") + "s";
    }}, 100);
  }}
  function stopTimer() {{
    if (timerHandle) {{ clearInterval(timerHandle); timerHandle = null; }}
  }}
  function setStatus(msg, cls) {{
    const el = $("statusBox");
    el.className = "status" + (cls ? " " + cls : "");
    el.innerHTML = msg;
  }}
  function getPayload() {{
    return {{
      idea: ($("idea").value || "").trim() || "Autonomous x402 API gateway for Solana AI agents",
      target_customer: ($("customer").value || "").trim() || "Solana developers & autonomous agents",
      proposed_solution: ($("solution").value || "").trim() || "Instant $0.50 USDC micropayments with cryptographic receipts"
    }};
  }}

  $("btnPreset").addEventListener("click", () => {{
    startTimer();
    $("idea").value = "Pay-per-call HTTP x402 intelligence APIs for autonomous Solana AI agents";
    $("customer").value = "AI agent developers and Solana DeFi builders";
    $("solution").value = "Zero-API-key USDC micropayments with deterministic output and notary receipts";
    setStatus("Example filled. Tap <strong>Test HTTP 402 (Free)</strong> or <strong>Pay $0.50 USDC &amp; Run</strong>.", "ok");
  }});

  async function requestQuote() {{
    startTimer();
    setStatus("Requesting live HTTP 402 quote from /api/v1/services/execute...", "");
    const t0 = performance.now();
    const res = await fetch("/api/v1/services/execute", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify({{ service_id: SERVICE_ID, payload: getPayload() }})
    }});
    const ms = Math.round(performance.now() - t0);
    const data = await res.json();
    if (res.status === 402 && data.quote) {{
      activeQuote = data.quote;
      setStatus(
        "HTTP 402 verified in <strong>" + ms + " ms</strong> &middot; Quote <code>" +
        data.quote.quote_id + "</code> &middot; Price: <strong>$" +
        Number(data.quote.price_usdc).toFixed(2) + " USDC</strong>.",
        "ok"
      );
      return data.quote;
    }}
    throw new Error(data.detail || data.error || ("Unexpected HTTP " + res.status));
  }}

  $("btnQuote").addEventListener("click", async () => {{
    try {{ await requestQuote(); }}
    catch (err) {{ setStatus("Quote error: " + err.message, "err"); }}
  }});

  async function deliverWithSignature(sig, quoteId) {{
    setStatus("Verifying Solana tx on-chain and generating Venture Dossier...", "");
    const res = await fetch("/api/v1/services/execute", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json", "X-Payment-Signature": sig }},
      body: JSON.stringify({{
        service_id: SERVICE_ID,
        quote_id: quoteId || (activeQuote && activeQuote.quote_id) || undefined,
        payment_signature: sig,
        payload: getPayload()
      }})
    }});
    const data = await res.json();
    if (!res.ok) {{
      throw new Error(data.detail || data.error || ("HTTP " + res.status));
    }}
    stopTimer();
    $("resultCard").style.display = "block";
    $("resultOut").textContent = JSON.stringify(data, null, 2);
    setStatus("Delivered in <strong>" + $("timer").textContent + "</strong>! Scroll down for your verified Dossier.", "ok");
  }}

  $("btnRunSig").addEventListener("click", async () => {{
    const sig = ($("manualSig").value || "").trim();
    if (!sig) {{ setStatus("Paste a Solana transaction signature first.", "err"); return; }}
    startTimer();
    try {{ await deliverWithSignature(sig, activeQuote && activeQuote.quote_id); }}
    catch (err) {{ setStatus("Verification error: " + err.message, "err"); }}
  }});

  function buildTransferCheckedInstruction(sourceAta, mintPk, destAta, ownerPk, amountRaw, decimals) {{
    const data = new Uint8Array(10);
    data[0] = 12; // SPL Token TransferChecked opcode (explicit mint + decimals for Phantom simulation)
    const view = new DataView(data.buffer);
    view.setBigUint64(1, amountRaw, true);
    data[9] = decimals;
    return new solanaWeb3.TransactionInstruction({{
      programId: new solanaWeb3.PublicKey(TOKEN_PROGRAM_ID),
      keys: [
        {{ pubkey: sourceAta, isSigner: false, isWritable: true }},
        {{ pubkey: mintPk, isSigner: false, isWritable: false }},
        {{ pubkey: destAta, isSigner: false, isWritable: true }},
        {{ pubkey: ownerPk, isSigner: true, isWritable: false }}
      ],
      data
    }});
  }}

  $("btnPay").addEventListener("click", async () => {{
    startTimer();
    try {{
      const provider = (window.phantom && window.phantom.solana) || window.solana;
      if (!provider || !provider.isPhantom) {{
        setStatus("Phantom wallet not detected. Open this page in the Phantom mobile browser or install Phantom.", "err");
        return;
      }}
      const quote = activeQuote || await requestQuote();
      setStatus("Connecting Phantom...", "");
      const connRes = await provider.connect();
      const ownerPk = connRes.publicKey;
      const mintPk = new solanaWeb3.PublicKey(USDC_MINT);
      const treasuryPk = new solanaWeb3.PublicKey(quote.treasury_wallet);
      const tokenProgPk = new solanaWeb3.PublicKey(TOKEN_PROGRAM_ID);
      const ataProgPk = new solanaWeb3.PublicKey(ATA_PROGRAM_ID);

      const [sourceAta] = solanaWeb3.PublicKey.findProgramAddressSync(
        [ownerPk.toBytes(), tokenProgPk.toBytes(), mintPk.toBytes()], ataProgPk
      );
      const [destAta] = solanaWeb3.PublicKey.findProgramAddressSync(
        [treasuryPk.toBytes(), tokenProgPk.toBytes(), mintPk.toBytes()], ataProgPk
      );

      const connection = new solanaWeb3.Connection(RPC_URL, "confirmed");
      const {{ blockhash }} = await connection.getLatestBlockhash("confirmed");
      const tx = new solanaWeb3.Transaction({{ recentBlockhash: blockhash, feePayer: ownerPk }});
      tx.add(buildTransferCheckedInstruction(sourceAta, mintPk, destAta, ownerPk, AMOUNT_RAW, USDC_DECIMALS));
      const memoText = "x402:" + SERVICE_ID + ":" + quote.quote_id.slice(0, 8);
      tx.add(new solanaWeb3.TransactionInstruction({{
        programId: new solanaWeb3.PublicKey(MEMO_PROGRAM_ID),
        keys: [{{ pubkey: ownerPk, isSigner: true, isWritable: false }}],
        data: new TextEncoder().encode(memoText)
      }}));

      setStatus("Approve $0.50 USDC TransferChecked in Phantom...", "");
      const sent = await provider.signAndSendTransaction(tx);
      const sig = sent.signature || sent;
      setStatus("Confirmed signature <code>" + String(sig).slice(0, 16) + "...</code>. Awaiting finality...", "");
      await connection.confirmTransaction(sig, "confirmed");
      await deliverWithSignature(sig, quote.quote_id);
    }} catch (err) {{
      setStatus("Payment cancelled or failed: " + (err && err.message ? err.message : String(err)), "err");
    }}
  }});
}})();
</script>
</body>
</html>"""


@router.api_route("/try", methods=["GET", "HEAD"])
def get_flagship_try_page():
    return HTMLResponse(
        content=_render_try_html(),
        headers={"Cache-Control": "public, max-age=30"},
    )

