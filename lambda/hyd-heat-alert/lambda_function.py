import json, os, math, urllib.request, urllib.parse
import boto3

sns = boto3.client("sns")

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

def band(hi, t):
    if hi >= 41 or t >= 40:
        return "Red"
    return "Amber" if hi >= 32 else "Green"

def handler(event, context):
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": 17.385, "longitude": 78.4867, "hourly": "temperature_2m,relative_humidity_2m",
        "timezone": "Asia/Kolkata", "forecast_days": 2})
    with urllib.request.urlopen(url, timeout=8) as r:
        h = json.loads(r.read())["hourly"]
    days = sorted({t[:10] for t in h["time"]})
    tmr = days[1]
    rows = [(heat_index_c(t, rh), t, h["time"][i][11:16]) for i, (t, rh) in
            enumerate(zip(h["temperature_2m"], h["relative_humidity_2m"]))
            if h["time"][i].startswith(tmr) and 12 <= int(h["time"][i][11:13]) <= 16]
    hi, t, hr = max(rows)
    b = band(hi, t)
    msg = (f"Heat outlook for {tmr}, 12-4 PM: {b}. Peak feels-like about {round(hi)}C (air {round(t)}C) around {hr}. "
           + {"Green": "Drink water regularly.", "Amber": "Plan a short shade break every hour and carry water.",
              "Red": "Plan a 10-minute shade break every hour and avoid long waits in open sun."}[b]
           + " General guidance, not medical advice.")
    if b != "Green" or event.get("force"):
        sns.publish(TopicArn=os.environ["TOPIC_ARN"], Subject=f"Hyderabad rider heat alert: {b}", Message=msg)
    return {"band": b, "message": msg}
