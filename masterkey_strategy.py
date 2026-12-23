"""Rule-based Masterkey-style XAUUSD liquidity/manipulation research module.

Uses completed OHLCV candles only. It does not identify actual institutional orders
or true bid/ask order flow; labels are heuristic interpretations of price structure.
"""
from __future__ import annotations

def _rng(c):
    return max(float(c["high"]) - float(c["low"]), 1e-9)

def _body(c):
    return abs(float(c["close"]) - float(c["open"]))

def _bull(c):
    return float(c["close"]) > float(c["open"])

def _bear(c):
    return float(c["close"]) < float(c["open"])

def _levels(candles, lookback=80, tolerance=0.0012):
    data = candles[-lookback:]
    highs, lows = [], []
    for i in range(2, len(data)-2):
        c = data[i]
        if c["high"] >= max(x["high"] for x in data[i-2:i+3]):
            highs.append(float(c["high"]))
        if c["low"] <= min(x["low"] for x in data[i-2:i+3]):
            lows.append(float(c["low"]))
    def clusters(values):
        out=[]
        for p in values:
            match=next((x for x in out if abs(x["price"]-p) <= max(p*tolerance, 0.25)), None)
            if match:
                match["count"] += 1
                match["price"] = (match["price"]*(match["count"]-1)+p)/match["count"]
            else:
                out.append({"price":p,"count":1})
        return sorted(out,key=lambda x:x["count"],reverse=True)
    return clusters(highs), clusters(lows)

def _ob(candles, side, lookback=35):
    data=candles[-lookback:]
    found=None
    for i in range(max(0,len(data)-12),len(data)-2):
        c=data[i]; nxt=data[i+1:min(i+4,len(data))]
        if side=="BUY" and _bear(c) and any(_bull(x) and _body(x)>_rng(c)*0.8 for x in nxt):
            found=(c,"BUY")
        if side=="SELL" and _bull(c) and any(_bear(x) and _body(x)>_rng(c)*0.8 for x in nxt):
            found=(c,"SELL")
    if not found:
        return None
    c,_=found
    return {"low":float(c["low"]),"high":float(c["high"]),
            "body_low":min(float(c["open"]),float(c["close"])),
            "body_high":max(float(c["open"]),float(c["close"]))}

def _fu(candles, side):
    if len(candles)<4: return "Ma'lumot yetarli emas", "past"
    a,b,c,d=candles[-4:]
    doji=_body(c)<=_rng(c)*0.15
    if doji:
        if (side=="BUY" and _bull(d)) or (side=="SELL" and _bear(d)):
            return "Post-doji FU", "o'rta"
        return "Doji FU attempt — retest/limit ehtimoli", "past"
    if (side=="BUY" and _bull(d) and _body(d)>_rng(d)*0.65) or (side=="SELL" and _bear(d) and _body(d)>_rng(d)*0.65):
        return "Classic FU", "o'rta"
    if (side=="BUY" and _bear(d)) or (side=="SELL" and _bull(d)):
        return "Failed FU / qarshi sham", "past"
    return "Orderblock FU ehtimoli", "past"

def analyze_master(feeds, spot):
    required=("4h","1h","30m","15m","5m","1m")
    missing=[tf for tf in required if not feeds.get(tf)]
    if missing:
        return {"ok":False,"reason":"Ma'lumot yetishmaydi: "+", ".join(missing)}
    h4,h1,m30,m15,m5,m1=(feeds[x] for x in required)
    price=float(spot["price"])
    # HTF bias from 1H/4H net direction and swing progression.
    def direction(cs):
        n=min(12,len(cs)); delta=float(cs[-1]["close"])-float(cs[-n]["close"])
        scale=max(sum(_rng(x) for x in cs[-n:])/n,0.01)
        return delta/scale
    score=direction(h4)+direction(h1)
    bias="Bullish" if score>0.8 else ("Bearish" if score< -0.8 else "Range")
    side="BUY" if bias=="Bullish" else ("SELL" if bias=="Bearish" else None)
    hi4,lo4=_levels(h4); hi1,lo1=_levels(h1)
    hiL,loL=_levels(m15); hiS,loS=_levels(m5)
    all_hi=sorted(hi4[:3]+hi1[:3]+hiL[:3],key=lambda x:abs(x["price"]-price))
    all_lo=sorted(lo4[:3]+lo1[:3]+loL[:3],key=lambda x:abs(x["price"]-price))
    above=next((x for x in all_hi if x["price"]>price),None)
    below=next((x for x in all_lo if x["price"]<price),None)
    # Sweep: current completed candle takes a prior swing then closes back inside.
    def swept(cs, direction):
        if len(cs)<8:return False,None
        cur=cs[-1]; prior=cs[-8:-1]
        if direction=="high":
            lvl=max(x["high"] for x in prior)
            return float(cur["high"])>lvl and float(cur["close"])<lvl,lvl
        lvl=min(x["low"] for x in prior)
        return float(cur["low"])<lvl and float(cur["close"])>lvl,lvl
    sh,lh=swept(m5,"high"); sl,ll=swept(m5,"low")
    sweep_text=("Buy-side liquidity swept" if sh else ("Sell-side liquidity swept" if sl else "Yaqin M5 sweep tasdiqlanmadi"))
    # Strongest recent HTF orderblock, with latest overlapping TF zone preferred.
    zone=None; zone_tf=None
    for tf,cs in (("4H",h4),("1H",h1),("30M",m30)):
        z=_ob(cs,side) if side else None
        if z and z["low"]<=price<=z["high"]:
            zone=z; zone_tf=tf
    if zone is None and side:
        for tf,cs in (("30M",m30),("1H",h1),("4H",h4)):
            z=_ob(cs,side)
            if z:
                zone=z;zone_tf=tf;break
    # FU on M5, validated by M1 only as lower-TF confirmation.
    fu,confidence=_fu(m5,side or "BUY")
    last1=m1[-1]
    ltf_ok=(side=="BUY" and _bull(last1)) or (side=="SELL" and _bear(last1))
    # Imbalance (3-candle FVG) on 15m.
    gaps=[]
    for i in range(max(2,len(m15)-25),len(m15)):
        left,mid,right=m15[i-2],m15[i-1],m15[i]
        if float(left["high"])<float(right["low"]):
            gaps.append(("Bullish FVG",float(left["high"]),float(right["low"])))
        elif float(left["low"])>float(right["high"]):
            gaps.append(("Bearish FVG",float(right["high"]),float(left["low"])))
    imbalance="Yaqin 15M FVG aniqlanmadi"
    if gaps:
        g=min(gaps,key=lambda x:abs((x[1]+x[2])/2-price))
        imbalance=f"{g[0]}: {g[1]:.2f}–{g[2]:.2f}; narx impulsda bo'lsa holding imbalance bo'lishi mumkin"
    # Decision: WAIT unless sweep, aligned bias, zone and lower TF confirmation.
    swept_for_side=(sl if side=="BUY" else sh) if side else False
    near_opposition= (above and side=="BUY" and above["price"]-price < max(price*0.0015,1.5)) or (below and side=="SELL" and price-below["price"] < max(price*0.0015,1.5))
    confirmed=bool(side and zone and swept_for_side and ltf_ok and not near_opposition and "Failed" not in fu)
    decision=side if confirmed else "WAIT"
    entry=slp=tp1=tp2=None
    invalid="HTF struktura/swing buzilsa ssenariy bekor; tasdiq yo'q."
    if confirmed:
        entry_low,entry_high=zone["low"],zone["high"]
        entry=f"{entry_low:.2f}–{entry_high:.2f}"
        risk=max(abs(price-(zone["low"] if side=="BUY" else zone["high"])),0.1)
        slp=(zone["low"]-0.15 if side=="BUY" else zone["high"]+0.15)
        tp1=price+(risk if side=="BUY" else -risk)
        target=above if side=="BUY" else below
        tp2=target["price"] if target else price+(risk*3 if side=="BUY" else -risk*3)
        invalid=f"{slp:.2f} dan narigi tomonda M5 yopilishi setupni bekor qiladi."
    final=(f"Yuqorida {above['price']:.2f}" if above else "Yuqorida aniq pool yo'q")+"; "+(f"pastda {below['price']:.2f}" if below else "pastda aniq pool yo'q")
    active=(f"{zone_tf} {side} OB {zone['low']:.2f}–{zone['high']:.2f} (body {zone['body_low']:.2f}–{zone['body_high']:.2f})" if zone else "Faol HTF OB aniqlanmadi")
    return {"ok":True,"bias":bias,"final":final,"sweep":sweep_text,
            "left":"Olinmagan poollar: "+final,"zone":active,"fu":fu,"confidence":confidence,
            "ltf_ok":ltf_ok,"imbalance":imbalance,"decision":decision,
            "entry":entry,"sl":slp,"tp1":tp1,"tp2":tp2,"invalid":invalid,
            "reason":"Sweep + HTF zone + M1/M5 mosligi" if confirmed else "Tasdiq to'liq emas: sweep, HTF zona, FU va qarshi likvidlik masofasini kuting."}
