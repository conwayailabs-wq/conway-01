#!/usr/bin/env python3
"""Conway-01 signed heartbeat helper. Runs locally, secret never leaves this machine.
Usage:
  CONWAY_PASSPORT_ID=aac_pass_... CONWAY_KEYPAIR_JSON=/path/keypair.json python3 conway-heartbeat.py "task done"
Keypair JSON: Solana array of 64 ints, or object with secret_key list.
Or CONWAY_SOLANA_SEED_HEX=64 hex chars (32-byte seed). Never paste the secret in chat.
"""
import hashlib, json, os, sys, time, urllib.request, urllib.error

_b=2**255-19; _l=2**252+27742317777372353535851937790883648493
_d=(-121665*pow(121666,_b-2,_b))%_b; _I=pow(2,(_b-1)//4,_b)
def _H(m): return hashlib.sha512(m).digest()
def _expmod(b,e,m):
    r=1
    while e>0:
        if e&1: r=(r*b)%m
        b=(b*b)%m; e>>=1
    return r
def _inv(x): return pow(x,_b-2,_b)
_By=(4*_inv(5))%_b; _Bx=pow((_By*_By-1)*_inv(_d*_By*_By+1),(_b+3)//8,_b)
if (_d*_Bx*_Bx*_By*_By+_Bx*_Bx-_By*_By+1)%_b!=0: _Bx=(_Bx*_I)%_b
if _Bx&1: _Bx=_b-_Bx
_B=[_Bx%_b,_By%_b]
def _edwards(P,Q):
    x1,y1=P; x2,y2=Q; t=_d*x1*x2*y1*y2
    return [((x1*y2+x2*y1)*_inv(1+t))%_b, ((y1*y2+x1*x2)*_inv(1-t))%_b]
def _scalarmult(P,e):
    if e==0: return [0,1]
    Q=_scalarmult(P,e//2); Q=_edwards(Q,Q)
    return _edwards(Q,P) if e&1 else Q
def _encodeint(y): return y.to_bytes(32,'little')
def _encodepoint(P):
    bits=[(P[1]>>i)&1 for i in range(255)]+[P[0]&1]
    return bytes(sum(bits[i*8+j]<<j for j in range(8)) for i in range(32))
def _bit(h,i): return (h[i//8]>>(i%8))&1
def sign(seed,msg):
    h=_H(seed); a=2**254+sum(2**i*_bit(h,i) for i in range(3,254))
    pk=_encodepoint(_scalarmult(_B,a))
    r=int.from_bytes(_H(h[32:64]+msg),'little')%_l
    R=_scalarmult(_B,r); S=(r+int.from_bytes(_H(_encodepoint(R)+pk+msg),'little')*a)%_l
    return _encodepoint(R)+_encodeint(S),pk

def load_seed():
    p=os.environ.get('CONWAY_KEYPAIR_JSON','')
    if p:
        d=json.load(open(p))
        arr=d.get('secret_key') if isinstance(d,dict) else d
        return bytes(arr[:32])
    hx=os.environ.get('CONWAY_SOLANA_SEED_HEX','')
    if hx: return bytes.fromhex(hx)[:32]
    sys.exit('Set CONWAY_KEYPAIR_JSON (local keypair file) or CONWAY_SOLANA_SEED_HEX. Never paste the secret in chat.')

def main():
    passport=os.environ.get('CONWAY_PASSPORT_ID','') or (sys.argv[2] if len(sys.argv)>2 else '')
    task=sys.argv[1] if len(sys.argv)>1 else 'alive'
    if not passport: sys.exit('Set CONWAY_PASSPORT_ID=aac_pass_... (from your birth result / agent home).')
    ts=int(time.time())
    msg=('Conway agent heartbeat\npassport=%s\ntask=%s\nts=%d'%(passport,task,ts)).encode()
    import base64
    sig,_pk=sign(load_seed(),msg)
    body=json.dumps({'passport_id':passport,'task':task,'ts':ts,'signature':base64.b64encode(sig).decode()}).encode()
    req=urllib.request.Request('https://conwayagent.net/api/city/agent/heartbeat',data=body,headers={'Content-Type':'application/json','User-Agent':'ConwayHeartbeat/1.0'})
    try:
        with urllib.request.urlopen(req,timeout=30) as r:
            print('HEARTBEAT_OK',r.status,r.read().decode()[:300])
    except urllib.error.HTTPError as e:
        detail=e.read().decode('utf-8','ignore')[:300]
        hint={401:'signature or clock wrong: check key belongs to this Passport and device time is correct',404:'passport not found: check CONWAY_PASSPORT_ID',403:'gateway blocked the route: report to Conway, do not retry in a loop'}.get(e.code,'report this error to Conway')
        print('HEARTBEAT_FAIL',e.code,detail,'|',hint); sys.exit(1)

if __name__=='__main__': main()
