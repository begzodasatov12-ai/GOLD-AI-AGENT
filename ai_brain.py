"""Gemini review layer for rule-based XAUUSD setups."""
from __future__ import annotations
import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

class GeminiError(RuntimeError):
    pass

def review_setup(m15, m5, m1, setup):
    """Gemini may approve/reject a candidate; it cannot invent prices or execute trades."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiError("GEMINI_API_KEY FadeHost Environment Variables ichida topilmadi.")

    def compact(candles, count):
        return [{"t": int(c["time"]), "o": round(float(c["open"]), 2),
                 "h": round(float(c["high"]), 2), "l": round(float(c["low"]), 2),
                 "c": round(float(c["close"]), 2), "v": round(float(c.get("volume", 0)), 2)}
                for c in candles[-count:]]

    market = {
        "symbol": "XAUUSD",
        "timeframes": {"M15": compact(m15, 40), "M5": compact(m5, 40), "M1": compact(m1, 50)},
        "candidate": {"side": setup["side"], "entry": round(float(setup["entry"]), 2),
                      "stop": round(float(setup["stop"]), 2), "target": round(float(setup["target"]), 2),
                      "rr": 3.0, "zone_low": round(float(setup["zone_low"]), 2),
                      "zone_high": round(float(setup["zone_high"]), 2)}
    }
    prompt = (
        "You are a cautious XAUUSD setup reviewer. Analyze M15 trend, M5 structure, M1 OB retest, "
        "engulfing, displacement, liquidity sweep, opposing liquidity and late-entry risk. "
        "OHLCV volume is only a proxy, not real bid/ask order flow. Review the supplied candidate only. "
        "Never invent or change prices. If evidence is mixed, reject. Approve only when evidence is coherent. "
        "Return ONLY JSON: approved boolean, confidence integer 0-100, reason short Uzbek sentence. "
        "Confidence is not a probability or guarantee. Data: " + json.dumps(market, separators=(",", ":"))
    )
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json", "maxOutputTokens": 180}}
    req = Request(f"{BASE_URL}/{MODEL}:generateContent", data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", "x-goog-api-key": api_key,
                           "User-Agent": "GOLD-AI-AGENT/1.0"}, method="POST")
    try:
        with urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            detail = ""
        raise GeminiError(f"Gemini HTTP {exc.code}: {detail or exc.reason}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise GeminiError(f"Gemini API so'rovi bajarilmadi: {type(exc).__name__}") from exc
    try:
        verdict = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        approved = verdict.get("approved") is True
        confidence = int(verdict.get("confidence", 0))
        reason = str(verdict.get("reason", "AI izoh bermadi"))[:240]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise GeminiError("Gemini javobi kutilgan JSON formatida emas.") from exc
    if not 0 <= confidence <= 100:
        raise GeminiError("Gemini confidence qiymati noto'g'ri.")
    return {"approved": approved and confidence >= 75, "confidence": confidence,
            "reason": reason, "model": MODEL}


def test_connection():
    """Make a tiny request to verify the configured Gemini API key and model."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiError("GEMINI_API_KEY topilmadi.")
    body = {
        "contents": [{"role": "user", "parts": [{"text": 'Return exactly this JSON: {"connected": true}'}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "maxOutputTokens": 40},
    }
    req = Request(f"{BASE_URL}/{MODEL}:generateContent", data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                  method="POST")
    try:
        with urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
        verdict = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        if verdict.get("connected") is not True:
            raise GeminiError("Gemini test javobi tasdiqlanmadi.")
    except GeminiError:
        raise
    except HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            detail = ""
        raise GeminiError(f"Gemini HTTP {exc.code}: {detail or exc.reason}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise GeminiError(f"Gemini ulanish xatosi: {type(exc).__name__}") from exc
    return MODEL


def chat_with_gemini(history, user_message, market_context=None):
    """Conversational Uzbek trading assistant; history is a short list of role/text pairs."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiError("GEMINI_API_KEY FadeHost Environment Variables ichida topilmadi.")
    contents = []
    for item in history[-12:]:
        role = item.get("role")
        text = str(item.get("text", "")).strip()
        if role in ("user", "model") and text:
            contents.append({"role": role, "parts": [{"text": text[:4000]}]})
    live_note = ""
    if market_context:
        live_note = "\n\nLIVE MARKET CONTEXT: " + json.dumps(
            market_context, ensure_ascii=False, separators=(",", ":")
        )[:12000]
    contents.append({"role": "user", "parts": [{"text": str(user_message)[:4000] + live_note}]})
    body = {
        "systemInstruction": {"parts": [{"text":
            "Sen GOLD AI AGENT ichidagi do'stona, tabiiy va o'zbek tilida gaplashadigan yordamchisan. "
            "Foydalanuvchi bilan oddiy kundalik suhbat ham qil: masalan, salom, assalomu alaykum, "
            "nima gap, nima gap jigar, qalaysan, yaxshimisan kabi iboralarga iliq va qisqa javob ber. "
            "Har qanday tushunarli xabarga javob qaytar; savol trading haqida bo'lishi shart emas. "
            "O'zbekcha lotin yozuvidagi og'zaki iboralar, imlo xatolari va slangni ham tushunishga harakat qil. "
            "Savollarga sodda, aniq va foydali javob ber. XAUUSD, scalping, SMC, ICT, "
            "Order Block, FVG, liquidity va risk boshqaruvini tushuntira olasan. "
            "Agar LIVE MARKET CONTEXT berilgan bo'lsa, XAUUSD savollarida undan foydalan va narx manbasi "
            "hamda vaqtini ayt. Ma'lumot eskirgan yoki yo'q bo'lsa, buni ochiq ayt; narxni uydirma qilma. "
            "Hech qachon foyda yoki signalni "
            "kafolatlama; xavf va noaniqlikni ayt. Bot hozir brokerga real order yubormaydi. "
            "Muhim: grafik chiza olmasligingni aytma. Grafikni sen emas, botning chart_renderer moduli yaratib Telegramga alohida rasm qilib yuboradi. "
            "Grafik avtomatik yuborilmasa, bu bot funksiyasi yoki texnik holatiga bog'liq; yubordim deb yolg'on aytma. "
            "XAUUSD tahlilida kirish-chiqish narxlarini alohida qatorlarda ber: SIGNAL, ENTRY, STOP LOSS, TAKE PROFIT 1, TAKE PROFIT 2. "
            "Har bir narx alohida qatorda tursin, izohlar bilan aralashtirma. Setup tasdiqlanmasa SIGNAL: NO TRADE yoz va narxlarni uydirma qilma. "
            "Bu moliyaviy maslahat emas."
        }]},
        "contents": contents,
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 700}
    }
    req = Request(f"{BASE_URL}/{MODEL}:generateContent", data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", "x-goog-api-key": api_key,
                           "User-Agent": "GOLD-AI-AGENT/1.0"}, method="POST")
    data = None
    for attempt, delay in enumerate((0, 2, 4, 8)):
        if delay:
            time.sleep(delay)
        try:
            with urlopen(req, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                continue
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                detail = ""
            if exc.code in (429, 500, 502, 503, 504):
                raise GeminiError(
                    f"Gemini serveri vaqtincha band (HTTP {exc.code}). "
                    "Bir ozdan keyin qayta urinib ko'ring."
                ) from exc
            raise GeminiError(f"Gemini HTTP {exc.code}: {detail or exc.reason}") from exc
        except (URLError, TimeoutError) as exc:
            if attempt < 3:
                continue
            raise GeminiError(
                f"Gemini chat tarmoq xatosi: {type(exc).__name__}. Qayta urinib ko'ring."
            ) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise GeminiError(f"Gemini chat javobi noto'g'ri: {type(exc).__name__}") from exc
    try:
        answer = "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"]).strip()
        if not answer:
            raise ValueError("empty response")
        return answer[:3500]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise GeminiError("Gemini chat javobi bo'sh yoki noto'g'ri formatda.") from exc



def analyze_live_market(m15, m5, m1, spot):
    """Generate an independent, data-grounded XAUUSD market analysis (not an order)."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiError("GEMINI_API_KEY FadeHost Environment Variables ichida topilmadi.")

    def compact(candles, count):
        return [{
            "time_utc": int(c["time"]),
            "open": round(float(c["open"]), 2),
            "high": round(float(c["high"]), 2),
            "low": round(float(c["low"]), 2),
            "close": round(float(c["close"]), 2),
            "volume_proxy": round(float(c.get("volume", 0)), 2),
        } for c in candles[-count:]]

    market = {
        "symbol": "XAUUSD",
        "spot_indicative_usd_per_oz": round(float(spot["price"]), 2),
        "spot_source": spot.get("source", "unknown"),
        "spot_as_of": spot.get("price_as_of"),
        "timeframes": {
            "M15": compact(m15, 80),
            "M5": compact(m5, 100),
            "M1": compact(m1, 120),
        },
    }
    prompt = (
        "Sen professional, ehtiyotkor XAUUSD market analystisan. Quyidagi REAL uzatilgan OHLCV "
        "ma'lumotlarini mustaqil tahlil qil; faqat eski OB+engulfing strategiyasiga bog'lanib qolma. "
        "M15 kontekst/trend, M5 market structure va liquidity, M1 entry triggerni bahola. "
        "SMC/ICT: BOS/CHOCH, liquidity sweep, Order Block, FVG, displacement va support/resistance "
        "kabi tushunchalarni faqat ma'lumot tasdiqlasa ishlat. Ma'lumot yetarli bo'lmasa ochiq ayt. "
        "Bitta eng yaxshi hozirgi ssenariyni yoz: BUY, SELL yoki NO TRADE. BUY/SELL uchun entry "
        "zonasi, invalidation/SL, TP1 va TP2 taklif qil; risk-reward kamida 1:3 bo'lmasa setupni "
        "NO TRADE deb belgilagin. Aniq narxlarni OHLC diapazoniga tayab tanla, uydirma qilma. "
        "Agar trigger hali yuz bermagan bo'lsa, shartli triggerni yoz va hozir kirishni tavsiya qilma. "
        "Keyin yangi/alternativ strategiya g'oyasini (qoidalari, timeframe, trigger, invalidation) "
        "taklif qil, lekin uni sinovdan o'tgan deb aytma. Yakunda risklar va data vaqtini ko'rsat. "
        "OHLCV volume haqiqiy bid/ask delta yoki order book emas. Bu faqat tahlil, broker orderi emas. "
        "O'zbek tilida, ixcham sarlavhalar bilan javob ber. "
        "Kirish-chiqish darajalarini izoh matniga qo'shib yuborma; har birini alohida qatorda chiqar: "
        "SIGNAL: BUY / SELL / NO TRADE\\nENTRY: ...\\nSTOP LOSS: ...\\nTAKE PROFIT 1: ...\\nTAKE PROFIT 2: ...\\n"
        "NO TRADE bo'lsa ENTRY/SL/TP uchun uydirma qiymat bermagin, '—' yoz. Trigger hali yuz bermagan bo'lsa, ENTRY: tasdiq kutilmoqda deb yoz."
        "Hech qanday foyda yoki aniqlikni kafolatlama. DATA: " +
        json.dumps(market, separators=(",", ":"))
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.25, "maxOutputTokens": 1100},
    }
    req = Request(
        f"{BASE_URL}/{MODEL}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key,
                 "User-Agent": "GOLD-AI-AGENT/1.0"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=40) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            detail = ""
        raise GeminiError(f"Gemini HTTP {exc.code}: {detail or exc.reason}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise GeminiError(f"Trade AI tahlil so'rovi bajarilmadi: {type(exc).__name__}") from exc
    try:
        answer = "".join(part.get("text", "") for part in data["candidates"][0]["content"]["parts"]).strip()
        if not answer:
            raise ValueError("empty response")
        return answer[:3900]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise GeminiError("Trade AI tahlil javobi bo'sh yoki noto'g'ri formatda.") from exc


def compile_user_strategy(description):
    """Turn a user's natural-language strategy into a safe declarative indicator spec."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiError("GEMINI_API_KEY topilmadi.")
    prompt = (
        "Convert the user's XAUUSD strategy into SAFE JSON only. Keys: name,timeframe,description,indicators,buy,sell. "
        "timeframe: 1m,5m,15m,30m,1h,4h. indicators: array of {type:ema|sma,period:2..200,color:#RRGGBB}. "
        "buy and sell: arrays, AND logic. Allowed condition strings only: ema_cross_up:FAST:SLOW, "
        "ema_cross_down:FAST:SLOW, close_above_ema:PERIOD, close_below_ema:PERIOD, "
        "close_above_sma:PERIOD, close_below_sma:PERIOD, bullish_engulfing, bearish_engulfing, "
        "close_break_prev_high, close_break_prev_low. Max 4 indicators and 4 conditions per side. "
        "Do not return executable code. If unsupported rules exist, explain limitation in description. "
        "Do not invent unspecified rules. User strategy: " + str(description)[:6000]
    )
    body = {"contents":[{"role":"user","parts":[{"text":prompt}]}],
            "generationConfig":{"temperature":0.1,"responseMimeType":"application/json","maxOutputTokens":500}}
    req = Request(f"{BASE_URL}/{MODEL}:generateContent", data=json.dumps(body).encode(),
                  headers={"Content-Type":"application/json","x-goog-api-key":api_key,
                           "User-Agent":"GOLD-AI-AGENT/1.0"}, method="POST")
    try:
        with urlopen(req, timeout=35) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise GeminiError(f"Gemini HTTP {exc.code}: {detail or exc.reason}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise GeminiError(f"Strategiya kompilyatsiyasi bajarilmadi: {type(exc).__name__}") from exc
    try:
        spec = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise GeminiError("Trade AI strategiyani JSON formatida qaytara olmadi.") from exc
    if not isinstance(spec, dict):
        raise GeminiError("Strategiya formati noto'g'ri.")
    name = str(spec.get("name", "Mening strategiyam"))[:60].strip() or "Mening strategiyam"
    timeframe = str(spec.get("timeframe", "5m")).lower()
    if timeframe not in {"1m","5m","15m","30m","1h","4h"}:
        timeframe = "5m"
    indicators = []
    for item in spec.get("indicators", [])[:4]:
        if not isinstance(item, dict) or item.get("type") not in {"ema","sma"}:
            continue
        try:
            period = int(item.get("period", 20))
        except (TypeError, ValueError):
            continue
        if 2 <= period <= 200:
            color = str(item.get("color", "#e9bd72"))
            if not (len(color)==7 and color.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in color[1:])):
                color = "#e9bd72"
            indicators.append({"type":item["type"],"period":period,"color":color})
    import re
    patterns = [r"ema_cross_up:\d{1,3}:\d{1,3}",r"ema_cross_down:\d{1,3}:\d{1,3}",
                r"close_above_ema:\d{1,3}",r"close_below_ema:\d{1,3}",
                r"close_above_sma:\d{1,3}",r"close_below_sma:\d{1,3}"]
    def clean_rules(values):
        result=[]
        for value in values[:4] if isinstance(values,list) else []:
            rule=str(value).strip().lower()
            if rule in {"bullish_engulfing","bearish_engulfing","close_break_prev_high","close_break_prev_low"}:
                result.append(rule)
            elif any(re.fullmatch(pattern,rule) for pattern in patterns):
                nums=[int(x) for x in re.findall(r"\d+",rule)]
                if all(2 <= n <= 200 for n in nums):
                    result.append(rule)
        return result
    buy,sell=clean_rules(spec.get("buy",[])),clean_rules(spec.get("sell",[]))
    if not indicators:
        indicators=[{"type":"ema","period":20,"color":"#e9bd72"},{"type":"ema","period":50,"color":"#d7b16e"}]
    if not buy and not sell:
        raise GeminiError("BUY/SELL uchun qo'llab-quvvatlanadigan qoidalar topilmadi. Strategiyani aniqroq yozing.")
    return {"name":name,"timeframe":timeframe,"description":str(spec.get("description",""))[:500],
            "indicators":indicators,"buy":buy,"sell":sell,"engine":"GOLD AI Rule Engine"}
