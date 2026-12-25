import sys, time, datetime, requests
RPC="https://api.mainnet-beta.solana.com"; W=sys.argv[1]
MINT="5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
USDC="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
def rpc(m,p):
    for _ in range(5):
        r=requests.post(RPC,json={"jsonrpc":"2.0","id":1,"method":m,"params":p},timeout=30)
        if r.status_code==429: time.sleep(2); continue
        j=r.json()
        if "error" in j: raise RuntimeError(j["error"])
        return j["result"]
sigs=[]; before=None
while len(sigs)<3000:
    page=rpc("getSignaturesForAddress",[W,{"limit":1000,**({"before":before} if before else {})}])
    if not page: break
    sigs+=page; before=page[-1]["signature"]
print("total sigs:",len(sigs))
for s in sigs:
    tx=rpc("getTransaction",[s["signature"],{"encoding":"jsonParsed","maxSupportedTransactionVersion":1}])
    time.sleep(0.15)
    if not tx or tx["meta"]["err"]: continue
    keys=[k["pubkey"] for k in tx["transaction"]["message"]["accountKeys"]]
    sol=0
    if W in keys:
        i=keys.index(W); sol=(tx["meta"]["postBalances"][i]-tx["meta"]["preBalances"][i])/1e9
    def tb(l): return sum(float(b["uiTokenAmount"]["uiAmountString"]) for b in l if b.get("owner")==W and b["mint"]==USDC)
    usdc=tb(tx["meta"]["postTokenBalances"])-tb(tx["meta"]["preTokenBalances"])
    ixs=list(tx["transaction"]["message"]["instructions"])
    for inner in tx["meta"].get("innerInstructions",[]): ixs+=inner["instructions"]
    burn=[(x["parsed"]["info"].get("authority"),x["parsed"]["info"].get("tokenAmount",{}).get("uiAmountString",x["parsed"]["info"].get("amount")))
          for x in ixs if x.get("parsed") and isinstance(x["parsed"],dict) and x["parsed"].get("type") in ("burn","burnChecked") and x["parsed"]["info"].get("mint")==MINT]
    when=datetime.datetime.fromtimestamp(tx["blockTime"], datetime.timezone.utc).isoformat() if tx.get("blockTime") else "?"
    if sol or usdc or burn:
        print(when, s["signature"], f"SOL {sol:+.6f}", f"USDC {usdc:+.6f}", "BURN" if burn else "", burn if burn else "", "signers:",keys[:2])
