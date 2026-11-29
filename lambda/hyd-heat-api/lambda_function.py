import json, os, math, time, uuid, decimal, base64, hashlib
import urllib.request, urllib.parse
import boto3

s3 = boto3.client("s3")
polly = boto3.client("polly")
TABLE = boto3.resource("dynamodb").Table(os.environ.get("TABLE", "RiderReports"))
BUCKET = os.environ["BUCKET"]
BBOX = (78.0001, 17.0684, 78.9179, 17.7874)   # lon_min, lat_min, lon_max, lat_max
HDRS = {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"}
LANGS = ("en", "hi", "te", "mr")
POLLY_LANG = {"en": "en-IN", "hi": "hi-IN"}
_stops, _wx = None, {}

def resp(code, body):
    return {"statusCode": code, "headers": HDRS, "body": json.dumps(body, default=float)}

def http_json(url):
    with urllib.request.urlopen(url, timeout=8) as r:
        return json.loads(r.read())

# ---------- heat risk ----------
def heat_index_c(t_c, rh):
    t = t_c * 9 / 5 + 32
    hi = 0.5 * (t + 61.0 + (t - 68.0) * 1.2 + rh * 0.094)
    if (hi + t) / 2 >= 80:
        hi = (-42.379 + 2.04901523*t + 10.14333127*rh - 0.22475541*t*rh - 0.00683783*t*t
- 0.05481717*rh*rh + 0.00122874*t*t*rh + 0.00085282*t*rh*rh - 0.00000199*t*t*rh*rh)
        if rh < 13 and 80 <= t <= 112:
            hi -= ((13 - rh) / 4) * math.sqrt((17 - abs(t - 95)) / 17)
        elif rh > 85 and 80 <= t <= 87:
            hi += ((rh - 85) / 10) * ((87 - t) / 5)
    return (hi - 32) * 5 / 9

def band(hi, t=None):
    if hi >= 41 or (t is not None and t >= 40):
        return "Red"
    return "Amber" if hi >= 32 else "Green"

ADVICE = {
    "Green": "Lower heat stress. Drink water regularly and use shade while waiting.",
    "Amber": "Elevated heat stress. Drink water often and take a short shade break every hour.",
    "Red": "High heat stress. Take a 10-minute break in shade every hour, drink water often, avoid long waits in open sun.",
}

ADVICE_I18N = {
    "hi": {
        "Green": "गर्मी का दबाव कम है। नियमित रूप से पानी पिएं और इंतजार करते समय छांव में रहें।",
        "Amber": "गर्मी का दबाव अधिक है। बार-बार पानी पिएं और हर घंटे छांव में थोड़ा आराम करें।",
        "Red": "अत्यधिक गर्मी का दबाव है। हर घंटे छांव में 10 मिनट का ब्रेक लें, बार-बार पानी पिएं और तेज धूप में लंबे समय तक न रुकें।",
    },
    "te": {
        "Green": "వేడి ఒత్తిడి తక్కువగా ఉంది. క్రమం తప్పకుండా నీరు త్రాగండి మరియు వేచి ఉన్నప్పుడు నీడలో ఉండండి.",
        "Amber": "వేడి ఒత్తిడి ఎక్కువగా ఉంది. తరచుగా నీరు త్రాగండి మరియు ప్రతి గంటకు నీడలో కొద్దిసేపు విశ్రాంతి తీసుకోండి.",
        "Red": "తీవ్రమైన వేడి ఒత్తిడి. ప్రతి గంటకు నీడలో 10 నిమిషాలు విశ్రాంతి తీసుకోండి, తరచుగా నీరు త్రాగండి, ఎండలో ఎక్కువసేపు వేచి ఉండకండి.",
    },
    "mr": {
        "Green": "उष्णतेचा ताण कमी आहे. नियमितपणे पाणी प्या आणि थांबताना सावलीत राहा.",
        "Amber": "उष्णतेचा ताण वाढलेला आहे. वारंवार पाणी प्या आणि दर तासाला सावलीत थोडा वेळ विश्रांती घ्या.",
        "Red": "तीव्र उष्णतेचा ताण आहे. दर तासाला सावलीत १० मिनिटे विश्रांती घ्या, वारंवार पाणी प्या आणि उन्हात जास्त वेळ थांबू नका.",
    },
}

def risk(q):
    lat, lon = float(q.get("lat", 17.385)), float(q.get("lon", 78.4867))
    pct = max(50.0, min(float(q.get("pct", 90)), 100.0))
    key = (round(lat, 2), round(lon, 2), q.get("sim", ""), pct)
    if key in _wx and time.time() - _wx[key][0] < 600:
        return _wx[key][1]
    if q.get("sim") == "may":
        d = http_json("https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "start_date": "2024-04-01", "end_date": "2025-05-31",
            "hourly": "temperature_2m,relative_humidity_2m", "timezone": "Asia/Kolkata"}))["hourly"]
        pts = [(t, rh) for ts, t, rh in zip(d["time"], d["temperature_2m"], d["relative_humidity_2m"])
               if ts[11:] == "14:00" and ts[5:7] in ("04", "05") and t is not None and rh is not None]
        pts.sort(key=lambda p: max(heat_index_c(*p), p[0]))
        t, rh = pts[int(pct / 100 * (len(pts) - 1))]
        hi = heat_index_c(t, rh)
        b = band(hi, t)
        label = ("Simulated hottest April-May 2 PM (2024-2025)" if pct >= 100 else
                 f"Simulated hot April-May afternoon, 2 PM ({int(pct)}th percentile, 2024-2025)")
        out = {"mode": "simulation", "label": label,
               "temp_c": t, "rh": rh, "heat_index_c": round(hi, 1), "band": b, "advice": ADVICE[b], "timeline": []}
    else:
        d = http_json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "current": "temperature_2m,relative_humidity_2m",
            "hourly": "temperature_2m,relative_humidity_2m", "timezone": "Asia/Kolkata", "forecast_days": 2}))
        c, h = d["current"], d["hourly"]
        hi = heat_index_c(c["temperature_2m"], c["relative_humidity_2m"])
        try:
            i0 = h["time"].index(c["time"][:13] + ":00")
        except ValueError:
            i0 = 0
        tl = []
        for i in range(i0, min(i0 + 12, len(h["time"]))):
            x = heat_index_c(h["temperature_2m"][i], h["relative_humidity_2m"][i])
            tl.append({"time": h["time"][i][11:16], "heat_index_c": round(x, 1), "band": band(x, h["temperature_2m"][i])})
        b = band(hi, c["temperature_2m"])
        out = {"mode": "live", "label": "Live forecast", "temp_c": c["temperature_2m"], "rh": c["relative_humidity_2m"],
               "heat_index_c": round(hi, 1), "band": b, "advice": ADVICE[b], "timeline": tl}
    out["disclaimer"] = "General guidance only, not medical advice."
    _wx[key] = (time.time(), out)
    return out

# ---------- stops ----------
def stops(q):
    global _stops
    if _stops is None:
        _stops = json.loads(s3.get_object(Bucket=BUCKET, Key="data/stops.json")["Body"].read())
    lat, lon = float(q["lat"]), float(q["lon"])
    typ, n = q.get("type"), min(int(q.get("n", 5)), 20)
    kx = 111.32 * math.cos(math.radians(lat))
    res = sorted(((math.hypot((s["lon"] - lon) * kx, (s["lat"] - lat) * 110.54), s)
                  for s in _stops if not typ or s["type"] == typ), key=lambda x: x[0])
    return [{**s, "km": round(d, 2)} for d, s in res[:n]]

# ---------- rider reports ----------
def post_report(event):
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    d = json.loads(body)
    typ, lat, lon = d.get("type"), float(d["lat"]), float(d["lon"])
    if typ not in ("water", "shade", "rest", "no_shade"):
        raise ValueError("bad type")
    if not (BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]):
        raise ValueError("outside coverage")
    item = {"id": uuid.uuid4().hex, "type": typ, "lat": decimal.Decimal(str(round(lat, 5))),
            "lon": decimal.Decimal(str(round(lon, 5))), "note": str(d.get("note", ""))[:100], "ts": int(time.time())}
    TABLE.put_item(Item=item)
    return {"ok": True, "id": item["id"]}

def get_reports():
    items = TABLE.scan(Limit=300).get("Items", [])
    return sorted(items, key=lambda x: x.get("ts", 0), reverse=True)

# ---------- voice & translation ----------
def speak(event):
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    d = json.loads(body)
    lang, key = d.get("lang", "hi"), d.get("key", "")
    if lang not in LANGS:
        raise ValueError("bad lang")
    if key.startswith("advice_") and key[7:] in ADVICE:
        band_key = key[7:]
        out = ADVICE[band_key] if lang == "en" else ADVICE_I18N[lang][band_key]
    elif key == "route":
        em = round(max(-5.0, min(float(d["extra_minutes"]), 30.0)), 1)
        sg = round(max(-100.0, min(float(d["shade_gain_pts"]), 100.0)))
        if lang == "en":
            out = f"The cooler route adds {em} minutes and has {sg} percent more tree-lined road."
        elif lang == "hi":
            out = f"ठंडा रास्ता {em} मिनट अधिक लेता है और इसमें {sg} प्रतिशत अधिक पेड़ों वाली सड़क है।"
        elif lang == "te":
            out = f"చల్లని మార్గం {em} నిమిషాలు అదనంగా పడుతుంది మరియు {sg} శాతం ఎక్కువ చెట్ల నీడ ఉన్న రహదారిని కలిగి ఉంది."
        else:
            out = f"थंड मार्गाला {em} मिनिटे जास्त लागतात आणि त्यात {sg} टक्के जास्त झाडांची सावली असलेला रस्ता आहे."
    else:
        raise ValueError("bad key")
    ck = hashlib.sha1(f"{lang}|{out}".encode()).hexdigest()[:20]
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=f"audio/{ck}.json")["Body"].read())
    except Exception:
        pass
    url = None
    if lang in POLLY_LANG:
        a = polly.synthesize_speech(Text=out, VoiceId="Kajal", Engine="neural",
                                    LanguageCode=POLLY_LANG[lang], OutputFormat="mp3")
        s3.put_object(Bucket=BUCKET, Key=f"audio/{ck}.mp3", Body=a["AudioStream"].read(), ContentType="audio/mpeg")
        url = f"/audio/{ck}.mp3"
    res = {"text": out, "audio_url": url, "lang": lang}
    s3.put_object(Bucket=BUCKET, Key=f"audio/{ck}.json", Body=json.dumps(res).encode(), ContentType="application/json")
    return res

def lambda_handler(event, context):
    rk, q = event.get("routeKey", ""), event.get("queryStringParameters") or {}
    try:
        if rk == "GET /risk":     return resp(200, risk(q))
        if rk == "GET /stops":    return resp(200, stops(q))
        if rk == "POST /report":  return resp(200, post_report(event))
        if rk == "GET /reports":  return resp(200, get_reports())
        if rk == "POST /speak":   return resp(200, speak(event))
        return resp(404, {"error": "not found"})
    except (KeyError, ValueError) as ex:
        return resp(400, {"error": f"bad request: {ex}"})
    except Exception as ex:
        print("ERR", repr(ex))
        return resp(500, {"error": "server error"})