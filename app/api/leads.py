import csv
import io
import json
import os
import re
import wave
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Query
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database.db import SessionLocal
from app.database.models import Lead
from app.telephony.plivo_client import start_outbound_call

router = APIRouter(
    prefix="/leads",
    tags=["Leads"]
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class LeadCreate(BaseModel):
    name: str
    phone: str
    email: str | None = None
    # Snapdeal legacy fields
    product_name: str | None = "LEWEL Grey Oversized T-Shirt"
    default_address: str | None = "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309"
    # Orange Retail Finance fields
    loan_id: str | None = None
    loan_type: str | None = "Two Wheeler Loan"
    emi_amount: int | None = 4850
    due_date: str | None = "05 Nov 2026"
    overdue_days: int | None = 0
    cibil_score: int | None = 740
    call_type: str | None = "soft"
    source: str | None = "manual"


class LeadUpdate(BaseModel):
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    loan_id: str | None = None
    loan_type: str | None = None
    emi_amount: int | None = None
    due_date: str | None = None
    overdue_days: int | None = None
    cibil_score: int | None = None
    call_type: str | None = None
    status: str | None = None
    payment_commitment_date: str | None = None


# =========================================================
# GET ALL LEADS (Supports both Snapdeal & Orange Finance)
# =========================================================
@router.get("")
def list_leads(db: Session = Depends(get_db)):
    leads = db.query(Lead).order_by(Lead.id.desc()).all()
    results = []
    for l in leads:
        results.append({
            "id": l.id,
            "name": l.name,
            "phone": l.phone,
            "email": l.email or "",
            # Snapdeal legacy fields
            "product_name": l.product_name or "LEWEL Grey Oversized T-Shirt",
            "default_address": l.default_address or "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309",
            "confirmed_phone": l.confirmed_phone or "",
            "confirmed_address": l.confirmed_address or "",
            "delivery_date": l.delivery_date or "",
            # Orange Retail Finance fields
            "loan_id": l.loan_id or f"ORFIL-TW-{10000 + l.id}",
            "loan_type": l.loan_type or "Two Wheeler Loan",
            "emi_amount": l.emi_amount if l.emi_amount is not None else 4850,
            "due_date": l.due_date or "05 Nov 2026",
            "overdue_days": l.overdue_days if l.overdue_days is not None else 0,
            "cibil_score": l.cibil_score if l.cibil_score is not None else 740,
            "call_type": l.call_type or "soft",
            "payment_commitment_date": l.payment_commitment_date or "",
            "payment_mode_preference": l.payment_mode_preference or "",
            # General status & tracking
            "status": l.status or "pending",
            "notes": l.notes or "",
            "recording_url": l.recording_url or "",
            "created_at": l.created_at.strftime("%Y-%m-%d %H:%M:%S") if l.created_at else "",
            "updated_at": l.updated_at.strftime("%Y-%m-%d %H:%M:%S") if l.updated_at else ""
        })
    return results


# =========================================================
# CREATE SINGLE LEAD / BORROWER
# =========================================================
@router.post("")
def create_lead(data: LeadCreate, db: Session = Depends(get_db)):
    lead = Lead(
        name=data.name.strip(),
        phone=data.phone.strip(),
        email=data.email.strip() if data.email else None,
        product_name=data.product_name.strip() if data.product_name else "LEWEL Grey Oversized T-Shirt",
        default_address=data.default_address.strip() if data.default_address else "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309",
        loan_id=data.loan_id.strip() if data.loan_id else f"ORFIL-TW-{90000 + int(data.phone[-4:] if len(data.phone) >= 4 else 1234)}",
        loan_type=data.loan_type.strip() if data.loan_type else "Two Wheeler Loan",
        emi_amount=data.emi_amount if data.emi_amount is not None else 4850,
        due_date=data.due_date.strip() if data.due_date else "05 Nov 2026",
        overdue_days=data.overdue_days if data.overdue_days is not None else 0,
        cibil_score=data.cibil_score if data.cibil_score is not None else 740,
        call_type=(data.call_type or "soft").lower(),
        status="pending",
        source=data.source or "manual"
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return {"success": True, "lead_id": lead.id}


# =========================================================
# CSV UPLOAD ENDPOINT (Supports Snapdeal & Orange Finance)
# =========================================================
@router.post("/upload")
async def upload_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are supported.")

    content = await file.read()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    added = 0
    updated = 0

    default_addr = "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309"
    default_prod = "LEWEL Grey Oversized T-Shirt"

    for row in reader:
        # Flexible header key normalization
        cleaned_row = {k.strip().lower().replace(" ", "_"): v.strip() for k, v in row.items() if k}

        name = cleaned_row.get("name") or cleaned_row.get("user_name") or cleaned_row.get("customer_name") or cleaned_row.get("borrower_name")
        phone = cleaned_row.get("phone") or cleaned_row.get("phone_number") or cleaned_row.get("mobile") or cleaned_row.get("number")
        email = cleaned_row.get("email") or cleaned_row.get("email_id") or ""
        
        # Snapdeal fields
        product = cleaned_row.get("product_name") or cleaned_row.get("product") or cleaned_row.get("item") or default_prod
        address = cleaned_row.get("address") or cleaned_row.get("delivery_address") or cleaned_row.get("default_address") or default_addr

        # Orange Retail Finance fields
        loan_id = cleaned_row.get("loan_id") or cleaned_row.get("loan_account_no") or cleaned_row.get("account_number") or ""
        loan_type = cleaned_row.get("loan_type") or cleaned_row.get("type_of_loan") or "Two Wheeler Loan"
        
        try:
            emi_amount = int(float(cleaned_row.get("emi_amount") or cleaned_row.get("emi") or 4850))
        except (ValueError, TypeError):
            emi_amount = 4850

        due_date = cleaned_row.get("due_date") or cleaned_row.get("due") or "05 Nov 2026"
        
        try:
            overdue_days = int(float(cleaned_row.get("overdue_days") or cleaned_row.get("days_overdue") or 0))
        except (ValueError, TypeError):
            overdue_days = 0

        try:
            cibil_score = int(float(cleaned_row.get("cibil_score") or cleaned_row.get("cibil") or 740))
        except (ValueError, TypeError):
            cibil_score = 740

        call_type = (cleaned_row.get("call_type") or ("hot" if overdue_days > 0 else "soft")).lower()

        if not name or not phone:
            continue

        clean_phone = phone.strip()
        existing = db.query(Lead).filter(Lead.phone == clean_phone).first()
        if existing:
            existing.name = name
            existing.email = email or existing.email
            existing.product_name = product
            existing.default_address = address
            if loan_id:
                existing.loan_id = loan_id
            existing.loan_type = loan_type
            existing.emi_amount = emi_amount
            existing.due_date = due_date
            existing.overdue_days = overdue_days
            existing.cibil_score = cibil_score
            existing.call_type = call_type
            if existing.status not in ("confirmed", "paid"):
                existing.status = "pending"
            updated += 1
        else:
            lead = Lead(
                name=name,
                phone=clean_phone,
                email=email if email else None,
                product_name=product,
                default_address=address,
                loan_id=loan_id or f"ORFIL-TW-{90000 + int(clean_phone[-4:] if len(clean_phone) >= 4 else 1234)}",
                loan_type=loan_type,
                emi_amount=emi_amount,
                due_date=due_date,
                overdue_days=overdue_days,
                cibil_score=cibil_score,
                call_type=call_type,
                status="pending",
                source="csv_upload"
            )
            db.add(lead)
            added += 1

    db.commit()
    return {
        "success": True,
        "added": added,
        "updated": updated,
        "message": f"Successfully processed CSV ({added} added, {updated} updated)."
    }


# =========================================================
# DOWNLOAD SAMPLE CSV TEMPLATES
# =========================================================
@router.get("/sample-csv")
def download_sample_csv():
    """Snapdeal Sample CSV Template"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["name", "phone", "email", "product_name", "address"])
    writer.writerow(["Priyanshu", "9876543210", "priyanshu@example.com", "LEWEL Grey Oversized T-Shirt", "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309"])
    writer.writerow(["Shubham", "9341530346", "shubham@example.com", "Denim Jeans Size 32", "Flat 402, Lotus Tower, Sector 62, Noida"])
    writer.writerow(["Amit Kumar", "9899887766", "", "LEWEL Round T-Shirt Grey", "House 14, Sector 15, Gurgaon, Haryana"])
    writer.writerow(["Rohit Sharma", "9822334455", "rohit@example.com", "Denim Jeans Size 34", "C-33, Mayur Vihar Phase 1, New Delhi"])

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=snapdeal_sample_leads.csv"}
    )


@router.get("/orange-sample-csv")
def download_orange_sample_csv():
    """Orange Retail Finance Sample CSV Template"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["name", "phone", "email", "loan_id", "loan_type", "emi_amount", "due_date", "overdue_days", "cibil_score", "call_type"])
    writer.writerow(["Ramesh Kumar", "9876543210", "ramesh.k@example.com", "ORFIL-TW-94812", "Two Wheeler Loan", 3850, "05 Nov 2026", 0, 760, "soft"])
    writer.writerow(["Vikas Singh", "9341530346", "vikas.s@example.com", "ORFIL-MLAP-42109", "Micro Loan Against Property (MLAP)", 14200, "12 Oct 2026", 22, 595, "hot"])
    writer.writerow(["Priya Sharma", "9899887766", "priya.s@example.com", "ORFIL-HL-88231", "Housing Loan", 18500, "Due Today", 0, 785, "soft"])
    writer.writerow(["Gurpreet Singh", "9822334455", "gurpreet@example.com", "ORFIL-TW-67123", "Two Wheeler Loan", 4650, "26 Sep 2026", 38, 560, "hot"])
    writer.writerow(["Anjali Verma", "9811223344", "anjali@example.com", "ORFIL-TW-31908", "Two Wheeler Loan", 3200, "08 Nov 2026", 0, 745, "soft"])

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=orange_retail_finance_loans.csv"}
    )


# =========================================================
# DOWNLOAD CALL TRANSCRIPT (.TXT)
# =========================================================
@router.get("/{lead_id}/transcript")
def download_transcript_txt(lead_id: int, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    messages = []
    if lead.notes:
        try:
            messages = json.loads(lead.notes)
        except Exception:
            pass

    is_orange = bool(lead.loan_id or (lead.call_type in ("soft", "hot")))
    output = io.StringIO()

    if is_orange:
        ist_offset = timedelta(hours=5, minutes=30)
        emi_val = lead.emi_amount if lead.emi_amount else 4850
        output.write("============================================================\n")
        output.write("ORANGE RETAIL FINANCE - OFFICIAL CALL TRANSCRIPT\n")
        output.write("Website: https://orangeretailfinance.com/ | RBI Regd NBFC\n")
        output.write("============================================================\n")
        output.write(f"Borrower Name        : {lead.name}\n")
        output.write(f"Phone Number         : {lead.phone}\n")
        output.write(f"Loan Account ID      : {lead.loan_id or 'ORFIL-LN-001'}\n")
        output.write(f"Loan Product Type    : {lead.loan_type or 'Two Wheeler Loan'}\n")
        output.write(f"Monthly EMI Amount   : ₹{emi_val:,}\n")
        output.write(f"Due Date             : {lead.due_date or '05 Nov 2026'}\n")
        output.write(f"Overdue Days         : {lead.overdue_days or 0} days\n")
        output.write(f"Current CIBIL Score  : {lead.cibil_score or 740}\n")
        output.write(f"Call Campaign Type   : {(lead.call_type or 'soft').upper()} CALL (Voice: {'Priya (Female)' if lead.call_type == 'soft' else 'Kabir (Male)'})\n")
        output.write(f"Account Status       : {(lead.status or 'pending').upper()}\n")
        if lead.payment_commitment_date:
            output.write(f"Payment Commitment   : {lead.payment_commitment_date}\n")
        if lead.payment_mode_preference:
            output.write(f"Payment Mode Pref    : {lead.payment_mode_preference}\n")
        if lead.call_at:
            call_ist = lead.call_at + ist_offset
            output.write(f"Call Initiated At    : {call_ist.strftime('%Y-%m-%d %H:%M:%S')} IST\n")
        elif lead.updated_at:
            upd_ist = lead.updated_at + ist_offset
            output.write(f"Last Record Update   : {upd_ist.strftime('%Y-%m-%d %H:%M:%S')} IST\n")
        output.write("============================================================\n\n")
        output.write("RECORDED CONVERSATION DIALOGUE:\n")
        output.write("------------------------------------------------------------\n\n")

        if not messages:
            output.write("No call dialogue recorded yet.\n")
        else:
            for idx, msg in enumerate(messages, 1):
                role = msg.get("role", "")
                content = msg.get("content", "").replace("[CALL_END]", "").strip()
                sender = f"Orange Finance AI ({'Priya' if lead.call_type == 'soft' else 'Kabir'})" if role == "assistant" else f"{lead.name} (Borrower)"
                output.write(f"[Turn {idx}] {sender}:\n{content}\n\n")

        output.write("------------------------------------------------------------\n")
        output.write("End of Orange Retail Finance Call Transcript\n")
        filename_prefix = f"orange_finance_transcript_{lead.loan_id or lead.id}"

    else:
        # Snapdeal format
        output.write("============================================================\n")
        output.write("SNAPDEAL AI VOICE AGENT - CALL TRANSCRIPT\n")
        output.write("============================================================\n")
        output.write(f"Customer Name      : {lead.name}\n")
        output.write(f"Phone Number       : {lead.phone}\n")
        output.write(f"Product            : {lead.product_name or '—'}\n")
        output.write(f"Call Status        : {(lead.status or 'pending').upper()}\n")
        output.write(f"Confirmed Address  : {lead.confirmed_address or lead.default_address or '—'}\n")
        if lead.delivery_date:
            output.write(f"Delivery Date      : {lead.delivery_date}\n")
        if lead.call_at:
            output.write(f"Call Date/Time     : {lead.call_at.strftime('%Y-%m-%d %H:%M:%S')}\n")
        output.write("============================================================\n\n")
        output.write("CONVERSATION DIALOGUE:\n")
        output.write("------------------------------------------------------------\n\n")

        if not messages:
            output.write("No transcript dialogue recorded yet.\n")
        else:
            for idx, msg in enumerate(messages, 1):
                role = msg.get("role", "")
                content = msg.get("content", "").replace("[CALL_END]", "").strip()
                sender = "Snapdeal AI Agent" if role == "assistant" else f"{lead.name} (Customer)"
                output.write(f"[Turn {idx}] {sender}:\n{content}\n\n")

        output.write("------------------------------------------------------------\n")
        output.write("End of Call Transcript\n")
        filename_prefix = f"snapdeal_transcript_lead_{lead.id}"

    output.seek(0)
    clean_name = re.sub(r"[^a-zA-Z0-9]", "_", lead.name).lower()
    filename = f"{filename_prefix}_{clean_name}.txt"
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode("utf-8")),
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
        }
    )


# =========================================================
# AUDIO SYNTHESIS HELPER FOR SIMULATED CALLS
# =========================================================
def generate_orange_simulated_audio(lead_id: int, lead_name: str, call_type: str, dialogues: list[dict]) -> str:
    """
    Synthesizes and stitches conversation audio for offline demo:
    - Soft call: Uses 'priya' (female voice) for AI, courteous & calm.
    - Hot call: Uses 'kabir' (male voice) for AI, firm & authoritative.
    """
    recordings_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "recordings")
    os.makedirs(recordings_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"call_orange_{lead_id}_{call_type}_{timestamp}.wav"
    filepath = os.path.join(recordings_dir, filename)

    from app.voice.tts import get_or_generate_pcm

    ai_speaker = "priya" if call_type == "soft" else "kabir"
    cust_speaker = "shubh" if ai_speaker == "priya" else "priya"
    silence = b"\x00" * int(16000 * 0.35 * 2)  # 350ms pause between turns
    pcm_data = bytearray()

    for msg in dialogues:
        role = msg.get("role")
        content = msg.get("content", "").replace("[CALL_END]", "").strip()
        if not content:
            continue
        try:
            spk = ai_speaker if role == "assistant" else cust_speaker
            chunk = get_or_generate_pcm(content, speaker=spk, target_sample_rate=16000)
            if chunk:
                pcm_data.extend(chunk)
                pcm_data.extend(silence)
        except Exception as e:
            print(f"[SIMULATED AUDIO ERROR] Failed to synthesize turn: {e}")

    if not pcm_data:
        pcm_data.extend(b"\x00" * 32000)

    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm_data)

    return f"/recordings/{filename}"


def generate_simulated_call_audio(lead_id: int, lead_name: str) -> str:
    """Legacy Snapdeal simulated audio generator"""
    recordings_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "recordings")
    os.makedirs(recordings_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"call_lead_{lead_id}_{timestamp}.wav"
    filepath = os.path.join(recordings_dir, filename)

    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    greeting_file = (
        "audio_cache/greeting_snapdeal_shubham_16k.pcm"
        if "shubham" in lead_name.lower()
        else ("audio_cache/greeting_snapdeal_priyanshu_16k.pcm" if "priyanshu" in lead_name.lower() else "audio_cache/greeting_snapdeal_default_16k.pcm")
    )
    cache_sequence = [
        greeting_file,
        "audio_cache/snapdeal_cod_en_16k.pcm",
        "audio_cache/snapdeal_phone_en_16k.pcm",
        "audio_cache/snapdeal_addr_ask_en_16k.pcm",
        "audio_cache/snapdeal_goodbye_en_16k.pcm"
    ]
    silence = b"\x00" * int(16000 * 0.45 * 2)
    pcm_data = bytearray()
    for rel_f in cache_sequence:
        full_f = os.path.join(base_dir, rel_f)
        if os.path.exists(full_f):
            with open(full_f, "rb") as fp:
                pcm_data.extend(fp.read())
                pcm_data.extend(silence)

    if not pcm_data:
        pcm_data.extend(b"\x00" * 32000)

    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm_data)

    return f"/recordings/{filename}"


# =========================================================
# TRIGGER LIVE CALL TO LEAD / BORROWER
# =========================================================
@router.post("/{lead_id}/call")
def call_lead(
    lead_id: int,
    call_type: str = Query("soft", description="'soft' (female voice, polite) or 'hot' (male voice, firm recovery)"),
    db: Session = Depends(get_db)
):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    from dotenv import load_dotenv
    load_dotenv(override=True)

    c_type = (call_type or lead.call_type or "soft").lower()
    lead.call_type = c_type
    lead.call_at = datetime.utcnow()
    db.commit()

    try:
        with open("call_debug.log", "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%H:%M:%S')}] [OUTBOUND CALL] Triggering Plivo outbound call for lead #{lead.id} ({lead.name}, {lead.phone}) [Type: {c_type}]\n")
    except Exception:
        pass
    result = start_outbound_call(phone=lead.phone, lead_id=lead.id, call_type=c_type)
    return result


# =========================================================
# SIMULATE DEMO CALL (FOR CLIENT PRESENTATION / OFFLINE DEMO)
# =========================================================
@router.post("/{lead_id}/simulate")
def simulate_lead_call(
    lead_id: int,
    call_type: str = Query("soft", description="'soft' or 'hot'"),
    db: Session = Depends(get_db)
):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    c_type = (call_type or lead.call_type or "soft").lower()
    lead.call_type = c_type

    from app.agent.engine import OrangeFinanceAgent

    agent = OrangeFinanceAgent(
        name=lead.name,
        phone=lead.phone,
        loan_id=lead.loan_id or f"ORFIL-TW-{10000 + lead.id}",
        loan_type=lead.loan_type or "Two Wheeler Loan",
        emi_amount=lead.emi_amount or 4850,
        due_date=lead.due_date or "05 November",
        overdue_days=lead.overdue_days if (lead.overdue_days is not None) else (0 if c_type == "soft" else 18),
        cibil_score=lead.cibil_score or (740 if c_type == "soft" else 610),
        call_type=c_type,
        lead_id=lead.id
    )

    # -----------------------------------------------------
    # SIMULATE MULTI-TURN CONVERSATION BASED ON CALL TYPE
    # -----------------------------------------------------
    agent.start()

    if c_type == "soft":
        # Turn 1: Customer politely confirms payment commitment today
        agent.process("हाँ जी, मैं आज शाम 6 बजे तक UPI से पेमेंट कर दूँगा।")
        lead.status = "promised_to_pay"
        lead.payment_commitment_date = "Today by 6:00 PM"
        lead.payment_mode_preference = "UPI Link"
    else:
        # Hot call: Customer gives excuse, agent gives consequences, customer yields
        agent.process("अरे अभी थोड़ा हाथ तंग है, अगले हफ़्ते तक दूँगा।")
        agent.process("ठीक है भाई, अभी मुझे पेमेंट लिंक भेज दो, मैं तुरंत कर देता हूँ।")
        lead.status = "promised_to_pay"
        lead.payment_commitment_date = "Immediate (Within 15 Mins)"
        lead.payment_mode_preference = "Instant Payment Link"

    # Synthesize realistic audio recording with Sarvam voices
    rec_url = generate_orange_simulated_audio(lead.id, lead.name, c_type, agent.messages)
    lead.recording_url = rec_url
    lead.call_at = datetime.utcnow()
    lead.notes = json.dumps(agent.messages, ensure_ascii=False)
    db.commit()
    db.refresh(lead)

    return {
        "success": True,
        "message": f"Interactive Orange Finance {c_type.upper()} call simulated for {lead.name}! Voice synthesized & recording saved.",
        "lead_id": lead.id,
        "call_type": c_type,
        "voice_speaker": "Priya (Female)" if c_type == "soft" else "Kabir (Male)",
        "status": lead.status,
        "payment_commitment_date": lead.payment_commitment_date,
        "payment_mode_preference": lead.payment_mode_preference,
        "recording_url": lead.recording_url
    }


# =========================================================
# LOAD HEALTHMUG DEMO CUSTOMERS (ONLY VIJAY & SHUBHAM MISHRA)
# =========================================================
@router.post("/load-healthmug-sample")
def load_healthmug_sample_leads(db: Session = Depends(get_db)):
    """
    Seeds only the 2 active demo customers for HealthMug:
      1. vijay (Order HM78453 - Homeopathy & Wellness, In Transit)
      2. shubham mishra (Order HM82719 - ABC Syrup & Prescription, Delivered)
    """
    db.query(Lead).filter(~Lead.name.ilike("%vijay%"), ~Lead.name.ilike("%shubham%")).delete(synchronize_session=False)
    db.commit()

    healthmug_customers = [
        {
            "name": "vijay",
            "phone": "8445722004",
            "email": "vijay@healthmug.demo",
            "loan_id": "HM78453",
            "product_name": "Dr. Reckeweg R89 Hair Care Drops & Arnica Montana",
            "default_address": "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309",
            "loan_type": "Homeopathy & Wellness",
            "emi_amount": 645,
            "due_date": "06 Nov 2026",
            "overdue_days": 0,
            "cibil_score": 750,
            "call_type": "support",
            "status": "in_transit",
            "payment_commitment_date": "In Transit (ETA: 6 Nov)",
            "payment_mode_preference": "TRK-HM78453",
        },
        {
            "name": "shubham mishra",
            "phone": "9354682931",
            "email": "shubham.mishra@healthmug.demo",
            "loan_id": "HM82719",
            "product_name": "ABC Syrup (200ml) & Telmisartan 40 mg",
            "default_address": "Flat 402, Lotus Tower, Sector 62, Noida, Uttar Pradesh",
            "loan_type": "Ayurveda & Prescription",
            "emi_amount": 480,
            "due_date": "02 Nov 2026",
            "overdue_days": 0,
            "cibil_score": 750,
            "call_type": "support",
            "status": "delivered",
            "payment_commitment_date": "Delivered (2 Nov)",
            "payment_mode_preference": "ORD-HM82719",
        },
    ]

    for item in healthmug_customers:
        existing = db.query(Lead).filter(Lead.phone == item["phone"]).first()
        if existing:
            existing.name = item["name"]
            existing.email = item["email"]
            existing.loan_id = item["loan_id"]
            existing.product_name = item["product_name"]
            existing.default_address = item["default_address"]
            existing.loan_type = item["loan_type"]
            existing.emi_amount = item["emi_amount"]
            existing.due_date = item["due_date"]
            existing.call_type = item["call_type"]
            existing.status = item["status"]
            existing.payment_commitment_date = item["payment_commitment_date"]
            existing.payment_mode_preference = item["payment_mode_preference"]
            existing.confirmed_address = None
            existing.confirmed_phone = None
        else:
            lead = Lead(
                name=item["name"],
                phone=item["phone"],
                email=item["email"],
                loan_id=item["loan_id"],
                product_name=item["product_name"],
                default_address=item["default_address"],
                loan_type=item["loan_type"],
                emi_amount=item["emi_amount"],
                due_date=item["due_date"],
                overdue_days=0,
                cibil_score=750,
                call_type=item["call_type"],
                status=item["status"],
                payment_commitment_date=item["payment_commitment_date"],
                payment_mode_preference=item["payment_mode_preference"],
                source="healthmug_seed"
            )
            db.add(lead)

    db.commit()
    return {
        "success": True,
        "message": "Loaded HealthMug customer records (vijay & shubham mishra).",
        "total": 2
    }


# =========================================================
# LOAD ORANGE FINANCE DEMO BORROWERS (1-CLICK DEMO DATA)
# =========================================================
@router.post("/load-orange-sample")
def load_orange_sample_leads(db: Session = Depends(get_db)):
    """
    Seeds realistic loan borrowers for Orange Retail Finance:
    - Soft call candidates: Upcoming EMIs, good CIBIL scores.
    - Hot call candidates: Overdue accounts, CIBIL downgrade warning, penal interest.
    """
    orange_borrowers = [
        {
            "name": "Ramesh Kumar",
            "phone": "9876543210",
            "email": "ramesh.k@example.com",
            "loan_id": "ORFIL-TW-94812",
            "loan_type": "Two Wheeler Loan",
            "emi_amount": 3850,
            "due_date": "05 Nov 2026",
            "overdue_days": 0,
            "cibil_score": 760,
            "call_type": "soft",
            "status": "pending",
            "recording_url": None
        },
        {
            "name": "Vikas Singh",
            "phone": "9341530346",
            "email": "vikas.s@example.com",
            "loan_id": "ORFIL-MLAP-42109",
            "loan_type": "Micro Loan Against Property (MLAP)",
            "emi_amount": 14200,
            "due_date": "12 Oct 2026",
            "overdue_days": 22,
            "cibil_score": 595,
            "call_type": "hot",
            "status": "escalated",
            "recording_url": None
        },
        {
            "name": "Priya Sharma",
            "phone": "9899887766",
            "email": "priya.sharma@example.com",
            "loan_id": "ORFIL-HL-88231",
            "loan_type": "Housing Loan",
            "emi_amount": 18500,
            "due_date": "Due Today",
            "overdue_days": 0,
            "cibil_score": 785,
            "call_type": "soft",
            "status": "pending",
            "recording_url": None
        },
        {
            "name": "Gurpreet Singh",
            "phone": "9822334455",
            "email": "gurpreet.s@example.com",
            "loan_id": "ORFIL-TW-67123",
            "loan_type": "Two Wheeler Loan",
            "emi_amount": 4650,
            "due_date": "26 Sep 2026",
            "overdue_days": 38,
            "cibil_score": 560,
            "call_type": "hot",
            "status": "legal_notice_warning",
            "recording_url": None
        },
        {
            "name": "Anjali Verma",
            "phone": "9811223344",
            "email": "anjali.v@example.com",
            "loan_id": "ORFIL-TW-31908",
            "loan_type": "Two Wheeler Loan",
            "emi_amount": 3200,
            "due_date": "08 Nov 2026",
            "overdue_days": 0,
            "cibil_score": 745,
            "call_type": "soft",
            "status": "promised_to_pay",
            "payment_commitment_date": "08 Nov by 4 PM",
            "payment_mode_preference": "WhatsApp UPI",
            "recording_url": None
        },
        {
            "name": "Sunita Patel",
            "phone": "9844001122",
            "email": "sunita.p@example.com",
            "loan_id": "ORFIL-MLAP-19402",
            "loan_type": "Micro Loan Against Property (MLAP)",
            "emi_amount": 22000,
            "due_date": "19 Oct 2026",
            "overdue_days": 15,
            "cibil_score": 620,
            "call_type": "hot",
            "status": "pending",
            "recording_url": None
        }
    ]

    added = 0
    updated = 0
    for item in orange_borrowers:
        existing = db.query(Lead).filter(Lead.phone == item["phone"]).first()
        if existing:
            existing.name = item["name"]
            existing.email = item["email"]
            existing.loan_id = item["loan_id"]
            existing.loan_type = item["loan_type"]
            existing.emi_amount = item["emi_amount"]
            existing.due_date = item["due_date"]
            existing.overdue_days = item["overdue_days"]
            existing.cibil_score = item["cibil_score"]
            existing.call_type = item["call_type"]
            existing.status = item["status"]
            existing.payment_commitment_date = item.get("payment_commitment_date")
            existing.payment_mode_preference = item.get("payment_mode_preference")
            existing.recording_url = item.get("recording_url")
            existing.notes = None
            updated += 1
        else:
            lead = Lead(
                name=item["name"],
                phone=item["phone"],
                email=item["email"],
                loan_id=item["loan_id"],
                loan_type=item["loan_type"],
                emi_amount=item["emi_amount"],
                due_date=item["due_date"],
                overdue_days=item["overdue_days"],
                cibil_score=item["cibil_score"],
                call_type=item["call_type"],
                status=item["status"],
                payment_commitment_date=item.get("payment_commitment_date"),
                payment_mode_preference=item.get("payment_mode_preference"),
                source="orange_demo_seed",
                recording_url=item.get("recording_url")
            )
            db.add(lead)
            added += 1

    db.commit()
    return {
        "success": True,
        "message": f"Successfully loaded Orange Retail Finance borrower portfolio ({added} created, {updated} updated).",
        "total": len(orange_borrowers)
    }


# =========================================================
# LOAD SNAPDEAL DEMO LEADS (PRESERVED FOR FUTURE DEMOS)
# =========================================================
@router.post("/load-sample")
def load_sample_leads(db: Session = Depends(get_db)):
    demo_leads = [
        {
            "name": "Shubham",
            "phone": "9341530346",
            "email": "shubham@example.com",
            "product_name": "Denim Jeans Size 32",
            "default_address": "Flat 402, Lotus Tower, Sector 62, Noida",
            "recording_url": "/recordings/call_lead_7_demo.wav"
        },
        {
            "name": "Amit Kumar",
            "phone": "9899887766",
            "email": "amit.kumar@example.com",
            "product_name": "LEWEL Round T-Shirt Grey",
            "default_address": "House 14, Sector 15, Gurgaon, Haryana",
            "recording_url": None
        },
        {
            "name": "Rohit Sharma",
            "phone": "9822334455",
            "email": "rohit.sharma@example.com",
            "product_name": "Denim Jeans Size 34",
            "default_address": "C-33, Mayur Vihar Phase 1, New Delhi",
            "recording_url": None
        },
        {
            "name": "Priyanshu",
            "phone": "9876543210",
            "email": "priyanshu@example.com",
            "product_name": "LEWEL Grey Oversized T-Shirt",
            "default_address": "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309",
            "recording_url": None
        }
    ]

    added = 0
    updated = 0
    for item in demo_leads:
        existing = db.query(Lead).filter(Lead.phone == item["phone"]).first()
        if existing:
            existing.name = item["name"]
            existing.email = item["email"]
            existing.product_name = item["product_name"]
            existing.default_address = item["default_address"]
            existing.status = "pending"
            existing.confirmed_phone = None
            existing.confirmed_address = None
            existing.delivery_date = None
            existing.notes = None
            existing.recording_url = item.get("recording_url")
            updated += 1
        else:
            lead = Lead(
                name=item["name"],
                phone=item["phone"],
                email=item["email"],
                product_name=item["product_name"],
                default_address=item["default_address"],
                status="pending",
                source="sample_seed",
                recording_url=item.get("recording_url")
            )
            db.add(lead)
            added += 1

    db.commit()
    return {
        "success": True,
        "message": f"Successfully loaded Snapdeal demo dataset ({added} created, {updated} refreshed to pending).",
        "total": len(demo_leads)
    }


# =========================================================
# EXPORT LEADS CSV
# =========================================================
@router.get("/export")
def export_leads_csv(db: Session = Depends(get_db)):
    leads = db.query(Lead).order_by(Lead.id.desc()).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "Borrower/Customer Name", "Phone", "Email", "Loan ID / Product",
        "Loan Type", "EMI Amount", "Due Date", "Overdue Days", "CIBIL Score",
        "Call Type", "Status", "Commitment Date", "Recording URL", "Last Updated"
    ])

    for l in leads:
        writer.writerow([
            l.id,
            l.name,
            l.phone,
            l.email or "",
            l.loan_id or l.product_name or "",
            l.loan_type or "",
            l.emi_amount if l.emi_amount is not None else "",
            l.due_date or "",
            l.overdue_days if l.overdue_days is not None else "",
            l.cibil_score if l.cibil_score is not None else "",
            l.call_type or "",
            l.status or "",
            l.payment_commitment_date or l.confirmed_address or "",
            l.recording_url or "",
            l.updated_at.strftime("%Y-%m-%d %H:%M:%S") if l.updated_at else ""
        ])

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=orange_finance_borrowers_export.csv"}
    )


# =========================================================
# CLEAR ALL LEADS (FOR CLEAN DEMO START)
# =========================================================
@router.delete("/clear")
def clear_leads(db: Session = Depends(get_db)):
    db.query(Lead).delete()
    db.commit()
    return {"success": True, "message": "All records cleared."}


# =========================================================
# UPDATE SINGLE LEAD / BORROWER RECORD
# =========================================================
@router.put("/{lead_id}")
def update_lead(lead_id: int, data: LeadUpdate, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Record not found")

    if data.name is not None:
        lead.name = data.name.strip()
    if data.phone is not None:
        lead.phone = data.phone.strip()
    if data.email is not None:
        lead.email = data.email.strip() or None
    if data.loan_id is not None:
        lead.loan_id = data.loan_id.strip() or lead.loan_id
    if data.loan_type is not None:
        lead.loan_type = data.loan_type.strip() or lead.loan_type
    if data.emi_amount is not None:
        lead.emi_amount = data.emi_amount
    if data.due_date is not None:
        lead.due_date = data.due_date.strip() or lead.due_date
    if data.overdue_days is not None:
        lead.overdue_days = data.overdue_days
    if data.cibil_score is not None:
        lead.cibil_score = data.cibil_score
    if data.call_type is not None:
        lead.call_type = data.call_type.strip().lower()
    if data.status is not None:
        lead.status = data.status.strip().lower()
    if data.payment_commitment_date is not None:
        lead.payment_commitment_date = data.payment_commitment_date.strip() or None

    lead.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(lead)
    return {"success": True, "lead_id": lead.id, "message": "Loan record updated successfully."}


# =========================================================
# DELETE SINGLE LEAD / BORROWER RECORD
# =========================================================
@router.delete("/{lead_id}")
def delete_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Record not found")

    db.delete(lead)
    db.commit()
    return {"success": True, "lead_id": lead_id, "message": "Loan record deleted successfully."}
