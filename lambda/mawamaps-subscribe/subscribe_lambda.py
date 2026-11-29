import base64, json, os, re, boto3

sns = boto3.client("sns", region_name=os.environ.get("AWS_REGION", "ap-southeast-2"))
TOPIC_ARN = os.environ["TOPIC_ARN"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

def resp(code, body):
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "POST,OPTIONS",
            "Access-Control-Allow-Headers": "content-type"
        },
        "body": json.dumps(body)
    }

def lambda_handler(event, context):
    method = (
        event.get("requestContext", {}).get("http", {}).get("method")
        or event.get("httpMethod")
        or ""
    ).upper()
    if method == "OPTIONS":
        return resp(200, {"ok": True})

    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", errors="ignore")
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return resp(400, {"error": "Invalid JSON payload."})

    email = str((data or {}).get("email", "")).strip().lower()
    if not EMAIL_RE.match(email):
        return resp(400, {"error": "Please enter a valid email address."})

    try:
        sns.subscribe(
            TopicArn=TOPIC_ARN,
            Protocol="email",
            Endpoint=email
        )
    except Exception as exc:
        return resp(500, {"error": f"Subscription error: {str(exc)}"})

    return resp(200, {
        "message": f"Confirmation email sent to {email}. Click Confirm subscription in your inbox to receive daily 6 PM heat alerts."
    })
