
import os
from datetime import datetime
from fastapi import APIRouter, Request, Response
from plivo.xml import ResponseElement, StreamElement
from dotenv import load_dotenv

load_dotenv(override=True)

router = APIRouter(
    prefix="/plivo",
    tags=["Plivo"]
)


def get_base_stream_url(request: Request) -> str:
    """
    Returns the base WebSocket stream URL for Plivo AudioStream.
    Prefers PLIVO_STREAM_URL in .env, otherwise derives from request host.
    """
    env_url = os.getenv("PLIVO_STREAM_URL", "").strip()
    if env_url:
        return env_url

    # Auto-derive from incoming request host
    host = request.headers.get("host", "127.0.0.1:8000")
    scheme = "wss" if request.url.scheme == "https" or "trycloudflare" in host else "ws"
    return f"{scheme}://{host}/voice/media"


# =========================================================
# PLIVO ANSWER URL ENDPOINT (XML Webhook)
# =========================================================
@router.api_route("/answer", methods=["GET", "POST"])
async def plivo_answer(request: Request):
    """
    Returns Plivo XML with <Stream> instruction to connect bidirectional
    audio stream over WebSockets at 16 kHz Linear PCM.
    Seamlessly handles both Inbound (customer calling support) and Outbound calls.
    """
    lead_id = request.query_params.get("lead_id")
    call_uuid = request.query_params.get("call_uuid")
    call_type = request.query_params.get("call_type")

    form_data = {}
    if request.method == "POST":
        try:
            form_data = dict(await request.form())
            if not call_uuid:
                call_uuid = form_data.get("CallUUID") or form_data.get("call_uuid")
            if not lead_id:
                lead_id = form_data.get("lead_id")
            if not call_type:
                call_type = form_data.get("call_type")
        except Exception:
            pass

    # Extract caller & callee identity (crucial for Inbound calls)
    from_phone = (
        request.query_params.get("From")
        or request.query_params.get("from")
        or form_data.get("From")
        or form_data.get("from")
        or ""
    ).strip()
    if from_phone.startswith(" "):
        from_phone = "+" + from_phone.strip()

    to_phone = (
        request.query_params.get("To")
        or request.query_params.get("to")
        or form_data.get("To")
        or form_data.get("to")
        or ""
    ).strip()
    if to_phone.startswith(" "):
        to_phone = "+" + to_phone.strip()
    direction = (
        request.query_params.get("Direction")
        or form_data.get("Direction")
        or form_data.get("direction")
        or ""
    ).lower()

    # If it's an inbound call or lead_id is missing, look up lead by caller's phone
    matched = None
    if not lead_id and from_phone:
        from app.agent.engine import find_lead_by_phone
        matched = find_lead_by_phone(from_phone)
        if matched:
            lead_id = str(matched.id)

    # Default to borrower's call_type or 'soft' for Orange Retail Finance
    # (HealthMug support default preserved below: call_type = "support")
    if not call_type:
        call_type = getattr(matched, "call_type", None) or "soft"

    # Fallback to most recent demo lead if still unresolved
    if not lead_id:
        from app.agent.engine import get_most_recent_lead
        recent = get_most_recent_lead()
        if recent:
            lead_id = str(recent.id)

    base_stream = get_base_stream_url(request)
    delimiter = "&" if "?" in base_stream else "?"

    stream_params = []
    if lead_id:
        stream_params.append(f"lead_id={lead_id}")
    if call_uuid:
        stream_params.append(f"call_uuid={call_uuid}")
    if call_type:
        stream_params.append(f"call_type={call_type}")
    if from_phone:
        stream_params.append(f"from={from_phone}")
    if to_phone:
        stream_params.append(f"to={to_phone}")

    full_stream_url = base_stream
    if stream_params:
        full_stream_url = f"{base_stream}{delimiter}{'&'.join(stream_params)}"

    # Log to call_debug.log
    try:
        with open("call_debug.log", "a", encoding="utf-8") as f:
            f.write(
                f"[{datetime.now().strftime('%H:%M:%S')}] [PLIVO ANSWER WEBHOOK] "
                f"Method={request.method}, Direction={direction or 'inbound'}, From={from_phone}, "
                f"LeadID={lead_id}, UUID={call_uuid}, StreamURL={full_stream_url}\n"
            )
    except Exception:
        pass

    # Trigger background greeting pre-warming if not already cached so WebSocket serves instantly
    import threading
    from app.telephony.plivo_client import prewarm_lead_greeting
    threading.Thread(
        target=prewarm_lead_greeting,
        args=(int(lead_id) if lead_id and str(lead_id).isdigit() else None, call_type),
        daemon=True
    ).start()

    # Build Plivo XML
    response = ResponseElement()
    stream = StreamElement(
        full_stream_url,
        bidirectional=True,
        contentType="audio/x-l16;rate=16000",
        keepCallAlive=True,
        streamTimeout=3600
    )
    response.add(stream)

    xml_content = response.to_string()
    return Response(content=xml_content, media_type="application/xml")


# =========================================================
# PLIVO STATUS / HANGUP WEBHOOK (OPTIONAL LOGGING)
# =========================================================
@router.api_route("/status", methods=["GET", "POST"])
@router.api_route("/hangup", methods=["GET", "POST"])
async def plivo_status_webhook(request: Request):
    form_data = {}
    if request.method == "POST":
        try:
            form_data = dict(await request.form())
        except Exception:
            pass

    try:
        with open("call_debug.log", "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%H:%M:%S')}] [PLIVO STATUS WEBHOOK] {request.method} {dict(request.query_params)} {form_data}\n")
    except Exception:
        pass
    return {"status": "ok"}
