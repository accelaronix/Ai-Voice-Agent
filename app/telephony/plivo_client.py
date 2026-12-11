import os
import re
import threading
import time
from datetime import datetime
from dotenv import load_dotenv
import plivo
from plivo.exceptions import PlivoRestError, ValidationError

load_dotenv(override=True)


# =========================================================
# CONFIGURATION
# =========================================================

def get_auth_id() -> str:
    return os.getenv("PLIVO_AUTH_ID", "").strip()


def get_auth_token() -> str:
    return os.getenv("PLIVO_AUTH_TOKEN", "").strip()


def get_caller_id() -> str:
    return os.getenv("PLIVO_CALLER_ID", "").strip()


def get_answer_url() -> str:
    return os.getenv("PLIVO_ANSWER_URL", "").strip()


def get_stream_url() -> str:
    return os.getenv("PLIVO_STREAM_URL", "").strip()


def validate_config():
    missing = []
    if not get_auth_id():
        missing.append("PLIVO_AUTH_ID")
    if not get_auth_token():
        missing.append("PLIVO_AUTH_TOKEN")
    if not get_caller_id():
        missing.append("PLIVO_CALLER_ID")
    if not get_answer_url():
        missing.append("PLIVO_ANSWER_URL")

    if missing:
        raise RuntimeError(
            "Missing Plivo environment variables: " + ", ".join(missing)
        )


def get_plivo_client() -> plivo.RestClient:
    validate_config()
    return plivo.RestClient(get_auth_id(), get_auth_token())


# =========================================================
# PHONE NUMBER NORMALIZATION (E.164)
# =========================================================

def normalize_phone_e164(phone: str, default_country_code: str = "+91") -> str:
    """
    Normalizes phone numbers to standard E.164 format for Plivo.
    Examples:
      '9341530346' -> '+919341530346'
      '09341530346' -> '+919341530346'
      '+91 93415-30346' -> '+919341530346'
      '919341530346' -> '+919341530346'
    """
    if not phone:
        return ""

    raw = str(phone).strip()
    # Remove whitespace, dashes, parentheses
    cleaned = re.sub(r"[\s\-\(\)]", "", raw)

    if cleaned.startswith("+"):
        return cleaned

    # Handle 11-digit number starting with 0 (e.g., 09341530346)
    if len(cleaned) == 11 and cleaned.startswith("0"):
        return default_country_code + cleaned[1:]

    # Handle 12-digit number starting with 91 (e.g., 919341530346)
    if len(cleaned) == 12 and cleaned.startswith("91"):
        return "+" + cleaned

    # Handle 10-digit standard Indian mobile number
    if len(cleaned) == 10:
        return default_country_code + cleaned

    # If it already looks like an international number without +, prefix +
    return "+" + cleaned


# =========================================================
# START OUTBOUND CALL
# =========================================================

def start_outbound_call(
    phone: str,
    lead_id: int | None = None,
    stream_url: str | None = None,
    answer_url: str | None = None,
    call_type: str = "soft"
) -> dict:
    """
    Triggers an outbound call via Plivo REST API.
    When the user answers, Plivo fetches answer_url which returns the <Stream> XML.
    """
    load_dotenv(override=True)
    validate_config()

    client = get_plivo_client()
    caller_id = normalize_phone_e164(get_caller_id())
    destination_phone = normalize_phone_e164(phone)

    # Use provided answer_url or fall back to .env
    base_answer = (answer_url or get_answer_url()).strip()

    # Append lead_id and call_type query parameters if available
    delimiter = "&" if "?" in base_answer else "?"
    params = []
    if lead_id:
        params.append(f"lead_id={lead_id}")
    if call_type:
        params.append(f"call_type={call_type}")
    full_answer_url = f"{base_answer}{delimiter}{'&'.join(params)}" if params else base_answer

    # Log to call_debug.log
    try:
        timestamp = datetime.now().strftime("%H:%M:%S")
        with open("call_debug.log", "a", encoding="utf-8") as f:
            f.write(
                f"[{timestamp}] [PLIVO CALL ATTEMPT] from={caller_id}, "
                f"to={destination_phone}, lead_id={lead_id}, answer_url={full_answer_url}\n"
            )
    except Exception:
        pass

    try:
        call_response = client.calls.create(
            from_=caller_id,
            to_=destination_phone,
            answer_url=full_answer_url,
            answer_method="POST"
        )

        # Pre-synthesize the borrower's greeting audio in background so when caller picks up,
        # the audio is 100% ready in cache with ZERO (0.00s) pickup delay!
        threading.Thread(
            target=prewarm_lead_greeting,
            args=(lead_id, call_type),
            daemon=True
        ).start()

        # Plivo response can be dict or object with request_id / message / api_id
        request_id = getattr(call_response, "request_id", None)
        if not request_id and isinstance(call_response, dict):
            request_id = call_response.get("request_id")

        message = getattr(call_response, "message", "call fired")
        if not message and isinstance(call_response, dict):
            message = call_response.get("message", "call fired")

        # Log to call_debug.log

        try:
            timestamp = datetime.now().strftime("%H:%M:%S")
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(
                    f"[{timestamp}] [PLIVO CALL SUCCESS] request_id={request_id}, message={message}\n"
                )
        except Exception:
            pass

        return {
            "success": True,
            "status_code": 200,
            "call_sid": request_id or "plivo_call_initiated",
            "message": message,
            "response": str(call_response)
        }

    except (PlivoRestError, ValidationError) as e:
        err_msg = str(e)
        status_code = getattr(e, "status_code", 400)
        print("PLIVO CALL ERROR:", err_msg)

        try:
            timestamp = datetime.now().strftime("%H:%M:%S")
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] [PLIVO CALL ERROR] {err_msg}\n")
        except Exception:
            pass

        return {
            "success": False,
            "status_code": status_code,
            "message": f"Plivo call failed: {err_msg}",
            "plivo_response": err_msg
        }

    except Exception as e:
        err_msg = f"{type(e).__name__}: {str(e)}"
        print("PLIVO CALL EXCEPTION:", err_msg)

        try:
            timestamp = datetime.now().strftime("%H:%M:%S")
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] [PLIVO CALL EXCEPTION] {err_msg}\n")
        except Exception:
            pass

        return {
            "success": False,
            "status_code": 500,
            "message": err_msg,
            "plivo_response": err_msg
        }


# =========================================================
# GREETING PRE-WARMING FOR ZERO-LATENCY PICKUP
# =========================================================

def prewarm_lead_greeting(lead_id: int | None, call_type: str = "soft", sample_rate: int = 16000):
    """
    Pre-synthesizes the opening greeting for the customer in the background
    the moment the call is initiated or answered, caching the PCM in memory.
    When the caller answers the phone, the greeting is retrieved in 0.000s!
    """
    try:
        from app.database.db import SessionLocal
        from app.database.models import Lead
        from app.agent.engine import VoiceAgent
        from app.voice.tts import get_or_generate_pcm, detect_language_code

        db = SessionLocal()
        lead = db.query(Lead).filter(Lead.id == lead_id).first() if lead_id else db.query(Lead).order_by(Lead.id.desc()).first()
        db.close()

        name = lead.name if lead else "Customer"
        c_type = (call_type or (getattr(lead, "call_type", "soft") if lead else "soft") or "soft").lower()
        speaker = "priya" if c_type in ("soft", "support", "inbound") else "kabir"
        loan_type = (getattr(lead, "loan_type", None) if lead else None) or "Two Wheeler Loan"
        emi_amount = (getattr(lead, "emi_amount", None) if lead else None) or 4850
        due_date = (getattr(lead, "due_date", None) if lead else None) or "05 November"
        overdue_days = (getattr(lead, "overdue_days", 0) if (lead and getattr(lead, "overdue_days", None) is not None) else (0 if c_type == "soft" else 14))

        greeting = VoiceAgent.build_greeting(
            name=name,
            loan_type=loan_type,
            emi_amount=emi_amount,
            due_date=due_date,
            overdue_days=overdue_days,
            call_type=c_type,
            product_name=getattr(lead, "product_name", None),
            default_address=getattr(lead, "default_address", None)
        )

        lang_code = detect_language_code(greeting)
        t0 = time.perf_counter()
        get_or_generate_pcm(greeting, target_sample_rate=sample_rate, language_code=lang_code, speaker=speaker)
        dt = time.perf_counter() - t0
        try:
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().strftime('%H:%M:%S')}] [PREWARM] Greeting cached for {name} ({speaker}, {c_type}) in {dt:.3f}s\n")
        except Exception:
            pass
    except Exception as e:
        try:
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().strftime('%H:%M:%S')}] [PREWARM WARNING] Pre-warming greeting failed: {e}\n")
        except Exception:
            pass


# =========================================================
# HANG UP CALL
# =========================================================

def hangup_call(call_uuid: str) -> dict:
    """
    Hangs up an active call on Plivo using its Call UUID.
    """
    if not call_uuid or call_uuid == "unknown":
        print("[PLIVO HANGUP] Skipped: call_uuid is missing or unknown.")
        return {"success": False, "message": "call_uuid is missing or unknown"}

    load_dotenv(override=True)
    validate_config()

    client = get_plivo_client()

    try:
        res = client.calls.hangup(call_uuid)
        try:
            timestamp = datetime.now().strftime("%H:%M:%S")
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] [PLIVO HANGUP SUCCESS] call_uuid={call_uuid}\n")
        except Exception:
            pass

        return {
            "success": True,
            "call_uuid": call_uuid,
            "response": str(res)
        }

    except Exception as e:
        err_msg = f"{type(e).__name__}: {str(e)}"
        print("Plivo hangup error:", err_msg)

        try:
            timestamp = datetime.now().strftime("%H:%M:%S")
            with open("call_debug.log", "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] [PLIVO HANGUP ERROR] call_uuid={call_uuid}, error={err_msg}\n")
        except Exception:
            pass

        return {
            "success": False,
            "call_uuid": call_uuid,
            "error": err_msg
        }
