import json, os, urllib.request, boto3

sns = boto3.client("sns", region_name=os.environ.get("AWS_REGION", "ap-southeast-2"))
TOPIC_ARN = os.environ["TOPIC_ARN"]
RISK_URL = "https://xbuplkp9w0.execute-api.ap-southeast-2.amazonaws.com/risk?lat=17.385&lon=78.4867"
APP_URL = "https://d2lb69nu220cws.cloudfront.net/"

SHIFT_ADVICE = {
    "green": (
        "Comfortable riding conditions across Hyderabad. Good window to take "
        "afternoon gig orders without heavy heat fatigue—still carry a water bottle "
        "and use shaded waiting spots between pickups."
    ),
    "amber": (
        "Moderate-to-high afternoon heat. Stack your heavy gig runs before 12:00 PM "
        "or after 4:00 PM, switch to Shadiest Route mode for midday deliveries, "
        "and take a 10-minute shade + water break every hour."
    ),
    "red": (
        "High heat-stress alert. Avoid continuous riding during 12:00 PM – 4:00 PM "
        "if possible, shift peak gig hours to morning/evening, and use MawaMaps "
        "to find tree-shaded corridors and nearby water stops."
    ),
}

def lambda_handler(event, context):
    band = "Amber"
    feels = 34
    try:
        with urllib.request.urlopen(RISK_URL, timeout=8) as r:
            d = json.loads(r.read().decode("utf-8"))
            band = str(d.get("band") or band).strip()
            if d.get("heat_index_c") is not None:
                feels = round(float(d["heat_index_c"]))
    except Exception:
        pass

    band_key = band.lower()
    if band_key not in SHIFT_ADVICE:
        band_key = "green" if feels < 32 else ("red" if feels >= 39 else "amber")

    gig_tip = SHIFT_ADVICE[band_key]
    subject = f"MawaMaps Rider Alert: {band} Heat (~{feels}C) | 12-4 PM Shift Guide"

    msg = (
        f"MawaMaps Daily Rider Outlook — Hyderabad\n\n"
        f"Peak Window (12:00 PM – 4:00 PM): {band} (feels like ~{feels}°C)\n\n"
        f"Shift & Gig Guidance:\n"
        f"{gig_tip}\n\n"
        f"Plan Shaded Routes & Water Stops:\n"
        f"{APP_URL}\n\n"
        f"(General rider guidance, not medical advice.)\n\n"
        f"Warm regards,\n"
        f"Team MawaMaps\n"
        f"Maps Find Fastest, Mawa Finds Shadiest!"
    )

    sns.publish(TopicArn=TOPIC_ARN, Subject=subject[:100], Message=msg)
    return {"ok": True, "band": band, "feels_like_c": feels}
