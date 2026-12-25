import json, urllib.request, sys

SIG = "3uVweTGCHnaRzaXwNHPivgbwsdJCjnJXUAYGH4Tfxi7uvVWDjgU6SVZKgtr6LHW75rbSfQYigEebKL8fgZTfoyg7"
RPC = "https://api.devnet.solana.com"

def rpc(method, params):
    b = json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode()
    req = urllib.request.Request(RPC, data=b, headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())

s = rpc("getSignatureStatuses", [[SIG], {"searchTransactionHistory": True}])["result"]["value"][0]
print("SIGNATURE_STATUS:", json.dumps(s, indent=2))

t = rpc("getTransaction", [SIG, {"encoding":"jsonParsed","maxSupportedTransactionVersion":0,"commitment":"finalized"}])["result"]
meta = t["meta"]
print("ERR:", meta.get("err"))
print("SLOT:", t["slot"])
print("BLOCK_TIME:", t.get("blockTime"))

pre  = {x["accountIndex"]: x for x in (meta.get("preTokenBalances") or [])}
post = {x["accountIndex"]: x for x in (meta.get("postTokenBalances") or [])}
for idx, pb in post.items():
    preb = pre.get(idx, {})
    pre_amt  = preb.get("uiTokenAmount", {}).get("uiAmount", 0)
    post_amt = pb.get("uiTokenAmount", {}).get("uiAmount", 0)
    owner = pb.get("owner","?")
    mint  = pb.get("mint","?")
    print(f"TOKEN_BALANCE acct_idx={idx} owner={owner} mint={mint} pre={pre_amt} -> post={post_amt}")
