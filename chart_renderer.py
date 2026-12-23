"""Render an annotated XAUUSD M5 chart for Telegram market analysis."""
from __future__ import annotations
import re
from io import BytesIO
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.ticker import MaxNLocator

def _prices(patterns, text, count=2):
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            values = re.findall(r"(?<![A-Za-z])\d{3,5}(?:[.,]\d{1,3})?", match.group(1))
            if values:
                return [float(v.replace(",", ".")) for v in values[:count]]
    return []

def _levels(text):
    return {
        "entry": _prices([r"(?:Entry\s*(?:zonasi|zone)?|Kirish\s*(?:zonasi|nuqtasi)?)[^\d]{0,50}([\d.,\s\-–]+)"], text),
        "sl": _prices([r"(?:Stop\s*Loss|\bSL\b|Invalidation)[^\d]{0,50}([\d.,\s\-–]+)"], text, 1),
        "tp1": _prices([r"(?:Take\s*Profit\s*1|\bTP1\b)[^\d]{0,50}([\d.,\s\-–]+)"], text, 1),
        "tp2": _prices([r"(?:Take\s*Profit\s*2|\bTP2\b)[^\d]{0,50}([\d.,\s\-–]+)"], text, 1),
    }

def build_market_chart(candles, analysis, spot):
    data = candles[-72:]
    if len(data) < 5:
        raise ValueError("Grafik uchun shamlar yetarli emas")
    levels = _levels(analysis)
    fig, (ax, info) = plt.subplots(1, 2, figsize=(13, 7), gridspec_kw={"width_ratios": [3.2, 1.35]})
    fig.patch.set_facecolor("#101820")
    for axis in (ax, info):
        axis.set_facecolor("#16232e")
        axis.tick_params(colors="#dce6ee", labelsize=8)
        for spine in axis.spines.values():
            spine.set_color("#526575")
    for i, candle in enumerate(data):
        o, h, low, c = (float(candle[k]) for k in ("open", "high", "low", "close"))
        color = "#24c78a" if c >= o else "#ff647c"
        ax.vlines(i, low, h, color=color, linewidth=1.0, zorder=2)
        ax.add_patch(Rectangle((i - .31, min(o, c)), .62, max(abs(c-o), .015),
                               facecolor=color, edgecolor=color, linewidth=.7))
    ax.set_xlim(-1, len(data))
    ax.grid(True, alpha=.16, color="#9fb2c1")
    ax.yaxis.set_major_locator(MaxNLocator(9))
    ax.set_title("XAUUSD · M5 PRICE ACTION", color="white", fontsize=13, weight="bold", pad=12)
    ax.set_ylabel("Narx (USD)", color="#dce6ee")
    ax.set_xlabel("Oxirgi yopilgan shamlar", color="#dce6ee")
    palette = {"ENTRY":"#f5c451", "SL":"#ff647c", "TP1":"#24c78a", "TP2":"#57b8ff"}
    labels = []
    if len(levels["entry"]) >= 2:
        lo, hi = sorted(levels["entry"][:2])
        ax.axhspan(lo, hi, color=palette["ENTRY"], alpha=.18)
        for value in (lo, hi):
            ax.axhline(value, color=palette["ENTRY"], linestyle="--", linewidth=1.2)
        labels.append(f"ENTRY ZONA  {lo:.2f} – {hi:.2f}")
    elif levels["entry"]:
        value = levels["entry"][0]
        ax.axhline(value, color=palette["ENTRY"], linestyle="--", linewidth=1.2)
        labels.append(f"ENTRY  {value:.2f}")
    for key, label in (("sl","SL"),("tp1","TP1"),("tp2","TP2")):
        if levels[key]:
            value = levels[key][0]
            ax.axhline(value, color=palette[label], linestyle=":" if label == "TP2" else "-", linewidth=1.35)
            labels.append(f"{label}  {value:.2f}")
    current = float(spot.get("price", data[-1]["close"]))
    ax.axhline(current, color="#e7edf2", alpha=.55, linestyle="-.", linewidth=.9)
    ax.text(.99, current, f"  SPOT {current:.2f}", transform=ax.get_yaxis_transform(),
            color="#e7edf2", fontsize=8, va="bottom", ha="right")
    info.axis("off")
    upper = analysis.upper()
    status = "NO TRADE" if "NO TRADE" in upper else ("BUY" if "BUY" in upper else ("SELL" if "SELL" in upper else "TAHLIL"))
    status_color = "#f5c451" if status == "NO TRADE" else ("#24c78a" if status == "BUY" else "#ff647c")
    info.text(.04,.95,"TRADE AI",color="white",fontsize=17,weight="bold",va="top")
    info.text(.04,.84,"HOLAT",color="#9fb2c1",fontsize=9,weight="bold")
    info.text(.04,.77,status,color=status_color,fontsize=19,weight="bold")
    info.text(.04,.65,"MUHIM DARAJALAR",color="#9fb2c1",fontsize=9,weight="bold")
    y=.57
    if labels:
        for line in labels:
            info.text(.04,y,line,color="#e7edf2",fontsize=9,va="top")
            y-=.075
    else:
        info.text(.04,y,"Aniq narx darajalari matndan topilmadi.",color="#e7edf2",fontsize=9,wrap=True)
    info.text(.04,.19,"M15 · trend\nM5 · struktura / likvidlik\nM1 · trigger",
              color="#9fb2c1",fontsize=9,linespacing=1.6)
    info.text(.04,.04,"Tahliliy ko'rinish. Broker orderi emas.",color="#9fb2c1",fontsize=7,wrap=True)
    fig.tight_layout(pad=2)
    output=BytesIO()
    fig.savefig(output,format="png",dpi=160,facecolor=fig.get_facecolor(),bbox_inches="tight")
    plt.close(fig)
    output.seek(0)
    return output
