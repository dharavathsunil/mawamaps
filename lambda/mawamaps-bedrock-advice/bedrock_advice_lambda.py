import json, os, re, datetime, boto3
from botocore.config import Config

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
BUCKET = os.environ.get("MAWA_BUCKET", "hyd-rider-heat-intel-2026")
ADMIN_TOPIC_ARN = os.environ.get("ADMIN_TOPIC_ARN", "")

bedrock = boto3.client(
    "bedrock-runtime",
    region_name=REGION,
    config=Config(connect_timeout=4, read_timeout=12, retries={"max_attempts": 1}),
)
sns = boto3.client("sns", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)

LANG_NAMES = {
    "en": "English",
    "hi": "Hindi (Devanagari script)",
    "te": "Telugu (Telugu script)",
    "mr": "Marathi (Devanagari script)",
}

MODEL_CANDIDATES = [
    "amazon.nova-lite-v1:0",
    "amazon.nova-2-lite-v1:0",
    "anthropic.claude-haiku-4-5-20251001-v1:0",
    "amazon.nova-pro-v1:0",
    "amazon.nova-micro-v1:0",
]

LOCALIZED_TEMPLATES = {
    "en": "Conditions show {risk} ({mode}). Prefer tree-lined shaded corridors for longer runs, stack peak deliveries outside harsh midday sun, and carry 1L water with regular shade breaks.",
    "hi": "मौसम स्थिति: {risk} ({mode})। लंबी डिलीवरी के लिए पेड़ की छांव वाले रास्तों को चुनें, दोपहर की तेज धूप से बचें, और 1 लीटर पानी साथ रखें।",
    "te": "ప్రస్తుత వాతావరణం: {risk} ({mode}). ఎక్కువ దూరం వెళ్లేటప్పుడు చెట్ల నీడ ఉన్న మార్గాలను ఎంచుకోండి, మధ్యాహ్నపు ఎండలో విరామం తీసుకుంటూ 1 లీటరు నీరు వెంట ఉంచుకోండి.",
    "mr": "सध्याची स्थिती: {risk} ({mode}). लांबच्या डिलिव्हरीसाठी झाडांच्या सावलीचे रस्ते निवडा, दुपारच्या कडक उन्हात विश्रांती घ्या आणि सोबत १ लिटर पाणी ठेवा.",
}

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[6-9]\d{9}$")

def _resp(code, body):
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Allow-Methods": "POST,OPTIONS",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }

def _call_bedrock(prompt, max_tokens=160):
    for mid in MODEL_CANDIDATES:
        try:
            out = bedrock.converse(
                modelId=mid,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": max_tokens, "temperature": 0.2},
            )
            txt = out["output"]["message"]["content"][0]["text"].strip()
            return txt, f"Amazon Bedrock · {mid.split('.')[1]}"
        except Exception:
            continue
    return None, "Amazon Bedrock"

def _regex_parse_route(q):
    cleaned = re.sub(r"[?!.,]+$", "", q.strip())
    m = re.search(
        r"(?:from\s+)?([A-Za-z0-9\s\-&']+?)\s+(?:to|towards|till|until)\s+([A-Za-z0-9\s\-&']+?)(?:\s+(?:in\s+the\s+shade|via\s+shade|shaded|route|by\s+bike|please|now))?$",
        cleaned,
        re.IGNORECASE,
    )
    if m:
        src = re.sub(r"^(?:i\s+want\s+to\s+go|i\s+wanna\s+go|take\s+me|go|ride|navigate|route)\s+(?:from\s+)?", "", m.group(1), flags=re.IGNORECASE).strip()
        dst = m.group(2).strip()
        if src and dst:
            return src, dst
    return "", ""

def lambda_handler(event, context):
    method = (event.get("requestContext", {}).get("http", {}).get("method") or "").upper()
    if method == "OPTIONS":
        return _resp(200, {"ok": True})

    try:
        payload = json.loads(event.get("body") or "{}")
    except Exception:
        payload = {}

    action = str(payload.get("action") or "advice").lower().strip()

    if action == "contact":
        if str(payload.get("website") or "").strip():
            return _resp(200, {"ok": True, "message": "Thanks! Your message has been received."})

        name = str(payload.get("name") or "").strip()[:100]
        email = str(payload.get("email") or "").strip()[:120]
        phone = re.sub(r"[\s\-+]", "", str(payload.get("phone") or "").strip())
        if phone.startswith("91") and len(phone) == 12:
            phone = phone[2:]
        topic = str(payload.get("topic") or "Suggestion").strip()[:60]
        message = str(payload.get("message") or "").strip()[:1500]

        if len(name) < 2:
            return _resp(400, {"ok": False, "error": "Please enter your name (at least 2 characters)."})
        if not EMAIL_RE.match(email):
            return _resp(400, {"ok": False, "error": "Please enter a valid email address (e.g. name@example.com)."})
        if phone and not PHONE_RE.match(phone):
            return _resp(400, {"ok": False, "error": "Mobile number must be a valid 10-digit number (or leave it blank)."})
        if len(message) < 8:
            return _resp(400, {"ok": False, "error": "Please write at least 8 characters in your message."})

        now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        record = {
            "timestamp_utc": now_utc,
            "name": name,
            "email": email,
            "mobile": phone or "Not provided",
            "topic": topic,
            "message": message,
        }
        try:
            key = f"contact-submissions/{now_utc.replace(':', '-')}_{re.sub(r'[^a-zA-Z0-9]', '', name)[:20]}.json"
            s3.put_object(
                Bucket=BUCKET,
                Key=key,
                Body=json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"),
                ContentType="application/json",
            )
        except Exception:
            pass

        if ADMIN_TOPIC_ARN:
            try:
                email_body = (
                    f"New MawaMaps Contact / Suggestion Submission\n"
                    f"--------------------------------------------\n"
                    f"Time (UTC): {now_utc}\n"
                    f"Name:       {name}\n"
                    f"Email:      {email}\n"
                    f"Mobile:     {phone or 'Not provided'}\n"
                    f"Category:   {topic}\n\n"
                    f"Message:\n{message}\n"
                )
                sns.publish(
                    TopicArn=ADMIN_TOPIC_ARN,
                    Subject=f"[MawaMaps] {topic} from {name}",
                    Message=email_body,
                )
            except Exception:
                pass

        return _resp(200, {
            "ok": True,
            "message": f"Thanks {name}! Your message has been sent to Dharavath Sunil. We will reply to {email} soon.",
        })

    risk_text = str(payload.get("risk") or "Green · feels like 24°C").strip()
    lang_code = str(payload.get("lang") or "en").lower().strip()
    sim = bool(payload.get("sim", False))
    lang_label = LANG_NAMES.get(lang_code, "English")

    if action == "parse_route":
        user_query = str(payload.get("query") or "").strip()
        if not user_query:
            return _resp(400, {"ok": False, "error": "Enter a route request."})

        prompt = (
            f"Extract the origin and destination places in Hyderabad, India from this rider request:\n"
            f"\"{user_query}\"\n"
            f"Return ONLY valid JSON with keys \"from\", \"to\", and \"tip\" (a 1-sentence shade/heat tip in {lang_label} under 25 words). "
            f"Example: {{\"from\": \"Madhapur\", \"to\": \"Secunderabad\", \"tip\": \"Prefer tree-lined KBR Park corridors and carry water.\"}}"
        )
        raw, model_label = _call_bedrock(prompt, max_tokens=140)
        src, dst, tip = "", "", ""
        if raw:
            try:
                m = re.search(r"\{.*\}", raw, re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    src = str(parsed.get("from") or "").strip()
                    dst = str(parsed.get("to") or "").strip()
                    tip = str(parsed.get("tip") or "").strip()
            except Exception:
                pass

        if not src or not dst:
            src, dst = _regex_parse_route(user_query)

        if not src or not dst:
            return _resp(200, {
                "ok": False,
                "error": "Try saying: 'From Madhapur to Secunderabad' or 'Gachibowli to Charminar'.",
            })

        if not tip:
            tip = f"Routing {src} → {dst} ({risk_text}). Check the green Shadiest route option for maximum canopy cover."

        return _resp(200, {"ok": True, "from": src, "to": dst, "tip": tip, "model": model_label})

    route_note = str(payload.get("route") or "Hyderabad city corridors").strip()
    prompt = (
        f"You are Mawa AI, a practical heat-safety and gig-shift advisor for two-wheeler delivery riders in Hyderabad, India.\n"
        f"Current telemetry: {risk_text} ({'Simulated May 2 PM heatwave' if sim else 'Live forecast'}).\n"
        f"Route context: {route_note}.\n"
        f"Write a concise, actionable 3-sentence tip in {lang_label} covering: "
        f"(1) best gig shift timing right now, (2) shaded routing / waiting advice in Hyderabad, and (3) hydration/cooling action. "
        f"Keep it under 65 words, warm and practical, no markdown bullets."
    )

    advice_text, used_model = _call_bedrock(prompt, max_tokens=140)
    if not advice_text:
        mode_str = "May 2 PM Sim" if sim else "Live"
        tpl = LOCALIZED_TEMPLATES.get(lang_code, LOCALIZED_TEMPLATES["en"])
        advice_text = tpl.format(risk=risk_text, mode=mode_str)

    return _resp(200, {"ok": True, "advice": advice_text, "model": used_model})
