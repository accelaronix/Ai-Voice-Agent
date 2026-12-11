import os
import re
import json
import socket
import requests
import urllib3.util.connection as urllib3_cn
from datetime import datetime, timedelta
from dotenv import load_dotenv

# Force IPv4 for external API calls (avoids 2.5s IPv6 AAAA timeout on api.healthmug.com)
urllib3_cn.allowed_gai_family = lambda: socket.AF_INET

load_dotenv()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")


# =========================================================
# DATABASE HELPER FUNCTIONS
# =========================================================

def update_lead_db(lead_id: int | None, **kwargs):
    if not lead_id:
        return
    try:
        from app.database.db import SessionLocal
        from app.database.models import Lead
        db = SessionLocal()
        lead = db.query(Lead).filter(Lead.id == lead_id).first()
        if lead:
            for k, v in kwargs.items():
                if hasattr(lead, k) and v is not None:
                    setattr(lead, k, v)
            db.commit()
        db.close()
    except Exception as e:
        print(f"Error updating lead {lead_id} in DB: {e}")


def find_lead_by_phone(phone_str: str):
    if not phone_str:
        return None
    try:
        from app.database.db import SessionLocal
        from app.database.models import Lead
        clean_digits = re.sub(r"\D", "", phone_str)[-10:]
        if len(clean_digits) < 6:
            return None
        db = SessionLocal()
        lead = db.query(Lead).filter(Lead.phone.like(f"%{clean_digits}%")).order_by(Lead.id.desc()).first()
        db.close()
        return lead
    except Exception as e:
        print(f"Error finding lead by phone {phone_str}: {e}")
        return None


def find_lead_by_id(lead_id: int):
    if not lead_id:
        return None
    try:
        from app.database.db import SessionLocal
        from app.database.models import Lead
        db = SessionLocal()
        lead = db.query(Lead).filter(Lead.id == lead_id).first()
        db.close()
        return lead
    except Exception as e:
        print(f"Error finding lead by ID {lead_id}: {e}")
        return None


def get_most_recent_lead():
    try:
        from app.database.db import SessionLocal
        from app.database.models import Lead
        db = SessionLocal()
        lead = db.query(Lead).order_by(Lead.id.desc()).first()
        db.close()
        return lead
    except Exception as e:
        print(f"Error getting recent lead: {e}")
        return None


def normalize_transcript(text: str) -> str:
    # Strip any Gurmukhi (Punjabi) characters so Punjabi is never processed
    clean = re.sub(r"[\u0A00-\u0A7F]+", " ", text)
    clean = re.sub(r"[।\.\,\?\!\-\'\"\`]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


# =========================================================
# ORANGE RETAIL FINANCE NLP & INTENT RECOGNITION
# =========================================================

DAYS_HI = {
    "Monday": "सोमवार", "Tuesday": "मंगलवार", "Wednesday": "बुधवार",
    "Thursday": "गुरुवार", "Friday": "शुक्रवार", "Saturday": "शनिवार", "Sunday": "रविवार"
}
MONTHS_HI = {
    "January": "जनवरी", "February": "फ़रवरी", "March": "मार्च", "April": "अप्रैल",
    "May": "मई", "June": "जून", "July": "जुलाई", "August": "अगस्त",
    "September": "सितंबर", "October": "अक्टूबर", "November": "नवंबर", "December": "दिसंबर"
}
DAYS_TE = {
    "Monday": "సోమవారం", "Tuesday": "మంగళవారం", "Wednesday": "బుధవారం",
    "Thursday": "గురువారం", "Friday": "శుక్రవారం", "Saturday": "శనివారం", "Sunday": "ఆదివారం"
}
MONTHS_TE = {
    "January": "జనవరి", "February": "ఫిబ్రవరి", "March": "మార్చి", "April": "ఏప్రిల్",
    "May": "మే", "June": "జూన్", "July": "జూలై", "August": "ఆగస్టు",
    "September": "సెప్టెంబర్", "October": "అక్టోబర్", "November": "నవంబర్", "December": "డిసెంబర్"
}


def get_today_str_en_hi() -> tuple[str, str]:
    now = datetime.now()
    day = now.strftime("%d")
    month_en = now.strftime("%b")
    month_full = now.strftime("%B")
    year = now.strftime("%Y")
    month_hi = MONTHS_HI.get(month_full, month_en)
    return f"{day} {month_en} {year}", f"{int(day)} {month_hi} {year}"


def get_grace_deadline_en_hi(days_ahead: int = 2) -> tuple[str, str]:
    target = datetime.now() + timedelta(days=days_ahead)
    day = int(target.strftime("%d"))
    month_en = target.strftime("%b")
    month_full = target.strftime("%B")
    month_hi = MONTHS_HI.get(month_full, month_en)
    return f"{day} {month_en}", f"{day} {month_hi}"


def get_today_str_en_te() -> tuple[str, str]:
    now = datetime.now()
    day = now.strftime("%d")
    month_en = now.strftime("%b")
    month_full = now.strftime("%B")
    year = now.strftime("%Y")
    month_te = MONTHS_TE.get(month_full, month_en)
    return f"{day} {month_en} {year}", f"{int(day)} {month_te} {year}"


def get_grace_deadline_en_te(days_ahead: int = 2) -> tuple[str, str]:
    target = datetime.now() + timedelta(days=days_ahead)
    day = int(target.strftime("%d"))
    month_en = target.strftime("%b")
    month_full = target.strftime("%B")
    month_te = MONTHS_TE.get(month_full, month_en)
    return f"{day} {month_en}", f"{day} {month_te}"


DAYS_TA = {
    "Monday": "திங்கட்கிழமை", "Tuesday": "செவ்வாய்க்கிழமை", "Wednesday": "புதன்கிழமை",
    "Thursday": "வியாழக்கிழமை", "Friday": "வெள்ளிக்கிழமை", "Saturday": "சனிக்கிழமை", "Sunday": "ஞாயிற்றுக்கிழமை"
}
MONTHS_TA = {
    "January": "ஜனவரி", "February": "பிப்ரவரி", "March": "மார்ச்", "April": "ஏப்ரல்",
    "May": "மே", "June": "ஜூன்", "July": "ஜூலை", "August": "ஆகஸ்ட்",
    "September": "செப்டம்பர்", "October": "அக்டோபர்", "November": "நவம்பர்", "December": "டிசம்பர்"
}


def get_today_str_en_ta() -> tuple[str, str]:
    now = datetime.now()
    day = now.strftime("%d")
    month_en = now.strftime("%b")
    month_full = now.strftime("%B")
    year = now.strftime("%Y")
    month_ta = MONTHS_TA.get(month_full, month_en)
    return f"{day} {month_en} {year}", f"{int(day)} {month_ta} {year}"


def get_grace_deadline_en_ta(days_ahead: int = 2) -> tuple[str, str]:
    target = datetime.now() + timedelta(days=days_ahead)
    day = int(target.strftime("%d"))
    month_en = target.strftime("%b")
    month_full = target.strftime("%B")
    month_ta = MONTHS_TA.get(month_full, month_en)
    return f"{day} {month_en}", f"{day} {month_ta}"


# Aliases for backward compatibility
get_today_str_en_ml = get_today_str_en_ta
get_grace_deadline_en_ml = get_grace_deadline_en_ta


def normalize_soft_due_date(due_date: str | None) -> str:
    """
    Ensures Soft Call due dates are never in the past relative to today's actual calendar date.
    If a stored due date (like '05 Nov 2026') is before today ('06 Nov 2026'), normalizes it to today's date.
    """
    today_en, _ = get_today_str_en_hi()
    if not due_date:
        return today_en
    s = due_date.strip()
    if s.lower() in ("due today", "today", "आज", "இன்று"):
        return today_en
    for fmt in ("%d %b %Y", "%d %B %Y", "%d %b", "%d %B"):
        try:
            parsed = datetime.strptime(s, fmt)
            now = datetime.now()
            year = parsed.year if "%Y" in fmt else now.year
            candidate = parsed.replace(year=year)
            if candidate.date() < now.date():
                return today_en
            break
        except Exception:
            continue
    return s


def is_refusal(text: str) -> bool:
    """
    Detects outright refusal to pay or refusal to pay this month
    (e.g., "नहीं, मुझे पेमेंट नहीं करनी", "मैं अगले महीने करूँगा", "main bilkul nahi dunga", "jo karna hai kar lo"),
    while distinguishing polite inability to pay *today* ("main aaj nahi kar paunga").
    """
    lower = text.lower()

    # Explicit refusal phrases (even if combined with 'agle mahine' / 'next month')
    hard_refusals_en = [
        "payment nahi karni", "payment nahi karna", "mujhe payment nahi", "pay nahi karna",
        "emi nahi deni", "emi nahi bharna", "emi nahi bharunga", "paisa nahi dunga",
        "paise nahi dunga", "jo karna hai kar lo", "dekh lunga", "bilkul nahi dunga",
        "kabhi nahi dunga", "wont pay", "won't pay", "not going to pay", "refuse to pay",
        "i will not pay", "dont want to pay", "don't want to pay", "next month karunga",
        "agle mahine karunga", "agle mahine dunga", "next month dunga", "pay next month"
    ]
    if any(r in lower for r in hard_refusals_en):
        return True

    hard_refusals_hi = [
        "पेमेंट नहीं करनी", "पेमेंट नहीं करना", "भुगतान नहीं करना", "भुगतान नहीं करूँगा",
        "भुगतान नहीं करूंगा", "मुझे पेमेंट नहीं", "ईएमआई नहीं भरूंगा", "ईएमआई नहीं देनी",
        "पैसा नहीं दूंगा", "पैसे नहीं दूंगा", "जो करना है कर लो", "देख लूंगा",
        "बिल्कुल नहीं दूंगा", "कभी नहीं दूंगा", "मना कर रहा", "नहीं देना है मुझे",
        "अगले महीने करूँगा", "अगले महीने करूंगा", "अगले महीने दूंगा", "अगले महीने दूँगा"
    ]
    if any(w in text for w in hard_refusals_hi):
        return True

    hard_refusals_te = [
        "కట్టను", "కట్టేది లేదు", "చెల్లించను", "పైసలు ఇవ్వను", "డబ్బులు ఇవ్వను", "డబ్బులు లేవు కట్టను",
        "వద్దు", "వచ్చే నెల కడతాను", "వచ్చే నెల", "ఏం చేసుకుంటారో చేసుకోండి", "కట్టే ప్రసక్తే లేదు",
        "ఇవ్వను", "కట్టేదే లేదు", "చెల్లించేది లేదు"
    ]
    if any(w in text for w in hard_refusals_te):
        return True

    hard_refusals_te_rom = [
        "kattanu", "chellinchanu", "kattedi ledu", "kattedhe ledu", "vacche nela", "vache nela",
        "paisalu ivvanu", "dabbu ivvanu", "ivvanu", "kattale", "kattanu nenu"
    ]
    if any(r in lower for r in hard_refusals_te_rom):
        return True

    hard_refusals_ta = [
        "கட்ட மாட்டேன்", "கட்டமாட்டேன்", "பணம் தர முடியாது", "தர மாட்டேன்", "தரமாட்டேன்",
        "கட்ட முடியாது", "அடுத்த மாதம் கட்டுகிறேன்", "அடுத்த மாதம் தருகிறேன்", "அடுத்த மாசம்",
        "என்ன வேண்டுமானாலும் செய்து கொள்ளுங்கள்", "கட்டும் எண்ணம் இல்லை", "செலுத்த மாட்டேன்"
    ]
    if any(w in text for w in hard_refusals_ta):
        return True

    hard_refusals_ta_rom = [
        "katta maaten", "kattamaaten", "katta maten", "thara maaten", "tharamaaten",
        "kattave maaten", "adutha maasam", "adutha masam", "kodukka maaten",
        "kodukkilla", "adaykkilla", "tharilla", "adakkilla"
    ]
    if any(r in lower for r in hard_refusals_ta_rom):
        return True

    # If the borrower is only saying "today / right now I can't pay" ("aaj nahi kar paunga", "abhi nahi"),
    # that is an inability-to-pay-today objection, NOT a permanent refusal!
    temporal_modifiers = [
        "aaj", "abhi", "filhal", "is waqt", "is samay", "today", "right now", "currently",
        "आज", "अभी", "फिलहाल", "इस समय", "इस वक्त", "कल", "परसों",
        "ఈరోజు", "ఇప్పుడు", "ఈ రోజు", "రేపు", "ఎల్లుండి", "సాయంత్రం", "eeroju", "ippudu", "repu", "ellundi",
        "inniku", "innaiku", "indru", "ippo", "ippoluthu", "naalaiku", "nalaiku", "naalai", "naale", "innu",
        "இன்று", "இப்போ", "இப்போது", "நாளை", "நாளைக்கு", "நாளை மறுநாள்", "மாலை", "சாயங்காலம்"
    ]
    if any(t in lower or t in text for t in temporal_modifiers):
        return False

    soft_refusals_en = [
        "nahi dunga", "nahi dungi", "nahi bharunga", "nahi bharna", "refuse"
    ]
    if any(r in lower for r in soft_refusals_en):
        return True
    soft_refusals_hi = [
        "नहीं दूंगा", "नहीं देंगे", "नहीं भरूंगा", "नहीं भरूँगा", "नहीं भरना",
        "கட்ட மாட்டேன்", "தர மாட்டேன்", "கொடுக்க மாட்டேன்"
    ]
    return any(w in text for w in soft_refusals_hi)


def is_excessive_delay_request(text: str, call_type: str = "soft") -> tuple[bool, str]:
    """
    Detects when the borrower asks for an unacceptably long extension (e.g., 1 week / 10 days / next month / salary date,
    or 2+ days in a Hot Call) so the agent can reject excessive delay and demand immediate payment or 48-hour cap.
    """
    lower = text.lower()
    if (
        any(w in lower for w in ["next month", "agle mahine", "agale mahine", "vacche nela", "vache nela", "adutha masam", "adutha maasam"])
        or any(w in text for w in ["अगले महीने", "अगले माह", "వచ్చే నెల", "వచ్చే మాసం", "அடுத்த மாதம்", "அடுத்த மாசம்"])
    ):
        return True, "next_month"

    excessive_en = [
        "1 hafta", "ek hafta", "ek hafte", "1 week", "one week", "next week", "a week", "after a week", "after one week",
        "7 days", "7 day", "7 din", "8 days", "8 din", "10 days", "10 day", "10 din", "after 10 days", "15 days", "15 din", "20 days",
        "few days", "several days", "after some days", "some days",
        "salary", "salery", "when salary", "after salary", "salary date", "salary will be coming", "salary aane ke baad",
        "shambalam", "sambalam", "oka vaaram", "vaaram", "7 rojulu", "10 rojulu", "15 rojulu",
        "oru vaaram", "1 vaaram", "adutha vaaram", "7 naal", "10 naal", "15 naal", "sambalam vanthathum", "sambalam vandhadhum",
        "oru aazhcha", "7 divasam", "10 divasam", "15 divasam"
    ]
    if any(re.search(rf"\b{re.escape(w)}\b", lower) for w in excessive_en):
        return True, "one_week"

    # Regex for "N days" where N >= 3 (for soft call) or N >= 2 (for hot call)
    if str(call_type).lower() == "hot":
        if re.search(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|do|rendu|irandu|randu|rand|moonu|moondru|moonnu|[2-9]|\d{2,})\s*(?:days?|din|naal|naatkal|divasam|rojulu)\b", lower):
            return True, "one_week"
        if any(w in lower for w in ["day after tomorrow", "parso", "naalai marunaal", "nalai marunal", "mattannal", "ellundi"]) or any(w in text for w in ["நாளை மறுநாள்", "இரண்டு நாள்", "2 நாள்", "ரெண்டு நாள்", "परसों", "दो दिन"]):
            return True, "one_week"
    else:
        if re.search(r"\b(?:three|four|five|six|seven|eight|nine|ten|teen|moonu|moondru|moonnu|[3-9]|\d{2,})\s*(?:days?|din|naal|naatkal|divasam|rojulu)\b", lower):
            return True, "one_week"

    # Match dates beyond grace period (> today + 2 days)
    MONTHS_PAT = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|ஜனவரி|பிப்ரவரி|மார்ச்|ஏப்ரல்|மே|ஜூன்|ஜூலை|ஆகஸ்ட்|செப்டம்பர்|அக்டோபர்|நவம்பர்|டிசம்பர்)"
    all_dm = re.findall(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTHS_PAT})\b", text, re.IGNORECASE)
    if not all_dm:
        all_md = re.findall(rf"\b({MONTHS_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", text, re.IGNORECASE)
        all_dm = [(d, m) for m, d in all_md]
    if all_dm:
        today_d = datetime.now().day
        max_delta = 1 if str(call_type).lower() == "hot" else 2
        if any((int(d) - today_d > max_delta or int(d) < today_d) for d, _ in all_dm):
            return True, "one_week"

    # Standalone date suffixes e.g. 15th, 20th
    all_suf = re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)\b", lower)
    if all_suf:
        today_d = datetime.now().day
        max_delta = 1 if str(call_type).lower() == "hot" else 2
        if any(int(d) - today_d > max_delta for d in all_suf):
            return True, "one_week"

    excessive_native = [
        "1 हफ़्ता", "1 हफ्ता", "एक हफ़्ता", "एक हफ्ता", "एक हफ़्ते", "एक हफ्ते", "अगले हफ़्ते", "अगले हफ्ते",
        "7 दिन", "10 दिन", "15 दिन", "सैलरी", "तनख्वाह", "वेतन",
        "ఒక వారం", "వారం రోజులు", "1 వారం", "7 రోజులు", "10 రోజులు", "15 రోజులు", "జీతం",
        "ஒரு வாரம்", "1 வாரம்", "அடுத்த வாரம்", "7 நாள்", "7 நாட்கள்", "10 நாள்", "10 நாட்கள்", "15 நாள்", "15 நாட்கள்",
        "சம்பளம்", "சம்பளம் வந்ததும்", "சம்பளம் வந்தவுடன்"
    ]
    if any(w in text for w in excessive_native):
        return True, "one_week"

    return False, ""


def extract_delay_phrase(text: str) -> tuple[str, str]:
    """
    Extracts customer's requested extension phrase in English and Tamil.
    Returns (phrase_en, phrase_ta)
    e.g. ("2 days", "2 நாட்கள்"), ("11 days", "11 நாட்கள்"), ("1 week", "1 வாரம்"), ("until salary", "சம்பளம் வரும் வரை")
    """
    lower = text.lower()
    word_to_num = {
        "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
        "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
        "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20",
        "ek": "1", "do": "2", "teen": "3", "char": "4", "paanch": "5", "panch": "5",
        "saat": "7", "das": "10", "oru": "1", "rendu": "2", "irandu": "2", "randu": "2", "rand": "2",
        "moonu": "3", "moondru": "3", "moonnu": "3", "naalu": "4", "naangu": "4", "anchu": "5", "aindhu": "5", "pathu": "10"
    }

    # 1. Look for explicit N days / din / naal / naatkal (digits or spelled-out words)
    m_days = re.findall(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|do|teen|char|rendu|irandu|randu|rand|moonu|moondru|moonnu|naalu|naangu|anchu|aindhu|pathu)\s*(?:days?|din|naal|naatkal|divasam|rojulu)\b", lower)
    if m_days:
        raw_val = m_days[-1]
        num = word_to_num.get(raw_val, raw_val)
        return f"{num} days", f"{num} நாட்கள்"

    m_ta_days = re.findall(r"(\d+|ஒரு|இரண்டு|ரெண்டு|மூன்று|மூணு|நான்கு|நாலு|ஐந்து|அஞ்சு|பத்து)\s*(?:நாட்கள்|நாள்)", text)
    if m_ta_days:
        ta_map = {"ஒரு": "1", "இரண்டு": "2", "ரெண்டு": "2", "மூன்று": "3", "மூணு": "3", "நான்கு": "4", "நாலு": "4", "ஐந்து": "5", "அஞ்சு": "5", "பத்து": "10"}
        raw_val = m_ta_days[-1]
        num = ta_map.get(raw_val, raw_val)
        return f"{num} days", f"{num} நாட்கள்"

    if any(w in lower for w in ["day after tomorrow", "parso", "naalai marunaal", "nalai marunal", "mattannal", "ellundi"]) or any(w in text for w in ["நாளை மறுநாள்", "परसों"]):
        return "2 days", "2 நாட்கள்"

    # 2. Look for weeks
    if any(w in lower for w in ["1 week", "one week", "a week", "1 hafta", "ek hafta", "oru vaaram", "1 vaaram"]) or any(w in text for w in ["ஒரு வாரம்", "1 வாரம்", "1 हफ़्ता", "1 हफ्ता"]):
        return "1 week", "1 வாரம்"
    if any(w in lower for w in ["2 weeks", "two weeks", "do hafte", "rendu vaaram", "irandu vaaram"]) or any(w in text for w in ["இரண்டு வாரம்", "2 வாரம்", "ரெண்டு வாரம்"]):
        return "2 weeks", "2 வாரம்"
    if "week" in lower or "hafta" in lower or "வாரம்" in text or "vaaram" in lower:
        return "1 week", "1 வாரம்"

    # 3. Look for month
    if any(w in lower for w in ["next month", "agle mahine", "adutha masam", "adutha maasam"]) or any(w in text for w in ["அடுத்த மாதம்", "அடுத்த மாசம்", "अगले महीने"]):
        return "next month", "அடுத்த மாதம்"

    # 4. Salary
    if any(w in lower for w in ["salary", "salery", "shambalam", "sambalam", "vetan", "tanxwah"]) or any(w in text for w in ["சம்பளம்", "सैलरी"]):
        return "until salary", "சம்பளம் வரும் வரை"

    return "an extension", "கூடுதல் அவகாசம்"


def extract_customer_specified_date(text: str, language: str = "en") -> tuple[str, str]:
    """
    Extracts customer's promised or requested target date/timeframe for both logging and speech.
    Returns (date_en, date_ta), e.g. ("15 Nov", "15 நவம்பர்"), ("in 3 days", "3 நாட்களில்").
    """
    lower = text.lower()
    MONTHS_PAT = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|ஜனவரி|பிப்ரவரி|மார்ச்|ஏப்ரல்|மே|ஜூன்|ஜூலை|ஆகஸ்ட்|செப்டம்பர்|அக்டோபர்|நவம்பர்|டிசம்பர்)"

    # Prioritize the date they promise to pay ("pay after 15th November", "pay on 20th", "15 நவம்பர் பிறகு கட்டுகிறேன்")
    m_pay = re.search(rf"(?:pay|clear|settle|karenge|katturen|kattugiren|கட்டுகிறேன்|கட்டுறேன்)\s+(?:you\s+)?(?:on\s+|after\s+|by\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTHS_PAT})", text, re.IGNORECASE)
    if not m_pay:
        m_pay = re.search(rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTHS_PAT})\s+(?:piragu|apram|பிறகு|அப்புறம்)?\s*(?:pay|katturen|kattugiren|கட்டுகிறேன்|கட்டுறேன்)", text, re.IGNORECASE)
    if m_pay:
        d_val = m_pay.group(1)
        m_val = m_pay.group(2).capitalize()[:3]
        return f"{d_val} {m_val}", f"{d_val} {m_val}"

    # Day + Month e.g. 15th November, 15 Nov, 15 நவம்பர்
    all_dm = re.findall(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTHS_PAT})\b", text, re.IGNORECASE)
    if all_dm:
        last_d, last_m = all_dm[-1]
        m_abbr = last_m.capitalize()[:3]
        return f"{last_d} {m_abbr}", f"{last_d} {m_abbr}"

    # Month + Day e.g. November 15
    all_md = re.findall(rf"\b({MONTHS_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", text, re.IGNORECASE)
    if all_md:
        last_m, last_d = all_md[-1]
        m_abbr = last_m.capitalize()[:3]
        return f"{last_d} {m_abbr}", f"{last_d} {m_abbr}"

    # Numeric day with suffix or date word
    m_num = re.search(r"\b(\d{1,2})(?:st|nd|rd|th|\s*tarikh|\s*tareekh|\s*date|\s*தேதி|\s*thedhi|\s*thedi)\b", lower)
    if m_num:
        day_n = int(m_num.group(1))
        if 1 <= day_n <= 31:
            return f"{day_n}th", f"{day_n}-ம் தேதி"

    # N days / after N days
    m_days = re.search(r"\b(?:after\s+)?(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+days?\b", lower)
    if m_days:
        val = m_days.group(1)
        num_map = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}
        val_str = num_map.get(val, val)
        return f"in {val_str} days", f"{val_str} நாட்களில்"

    if any(w in lower for w in ["tomorrow", "kal", "naalaiku", "nalaiku", "naalai", "naale", "repu"]):
        return "tomorrow", "நாளை"
    if any(w in lower for w in ["day after tomorrow", "parso", "naalai marunaal", "mattannal", "ellundi"]):
        return "day after tomorrow", "நாளை மறுநாள்"
    if any(w in lower for w in ["today evening", "inniku evening", "innaiku evening", "aaj shaam"]):
        return "this evening", "இன்று மாலை"

    if any(w in lower for w in ["salary", "salery", "shambalam", "sambalam"]):
        return "after salary", "சம்பளம் வந்ததும்"
    if "week" in lower or "hafta" in lower or "vaaram" in lower:
        return "next week", "அடுத்த வாரம்"
    if "next month" in lower or "agle mahine" in lower or "adutha masam" in lower or "adutha maasam" in lower:
        return "next month", "அடுத்த மாதம்"

    return "an extended date", "கூடுதல் அவகாசம்"


def is_consequences_inquiry(text: str) -> bool:
    """
    Detects if the customer asks what will happen if they do not pay
    (e.g., 'So what will happen if I don't pay the money?', 'kya hoga agar nahi diya?', 'enna aagum?').
    """
    lower = text.lower()
    triggers_en = [
        "what will happen", "what happens", "what happen", "what will u do", "what will you do",
        "consequences", "action will be taken", "what action", "what if i dont pay",
        "what if i don t pay", "what if i don't pay", "kya hoga", "kya action", "kya karenge"
    ]
    if any(t in lower for t in triggers_en):
        return True
    triggers_ta = [
        "என்ன ஆகும்", "என்ன நடக்கும்", "கட்டவில்லை என்றால் என்ன ஆகும்", "கட்டலனா என்ன ஆகும்", "என்ன நடவடிக்கை",
        "enna aagum", "enna agum", "enna nadakkum", "kattalana enna", "enna action"
    ]
    if any(t in text or t in lower for t in triggers_ta):
        return True
    return False


def is_delay_clarification_or_argument(text: str) -> bool:
    """
    Detects when the customer is clarifying or arguing about the number of days or timeframe
    (e.g. 'I told you I will pay after 11 days, why are you taking me 10 days?',
          'I said 11 days not 10', 'why are you saying 10 days?', '11 naal sonnen 10 illa').
    """
    lower = text.lower()

    # 1. Asking why the agent said a certain number of days or taking X days
    if re.search(r"\bwhy\s*(?:are you\s*)?(?:taking|saying|say|taking me|telling)\b", lower):
        return True
    if re.search(r"\bwhy\s*\d+\s*(?:days?|din|naal|naatkal|divasam)?\b", lower):
        return True
    if any(w in lower for w in ["kyu bol rahe", "kyun bol rahe", "kyu bol", "kyu keh rahe"]):
        return True
    if any(w in text or w in lower for w in ["ஏன்", "எதுக்கு", "yen", "ethukku", "eduku"]):
        if any(d in text or d in lower for d in ["நாள்", "நாட்கள்", "naal", "days", "day", "10", "11"]):
            return True

    # 2. Negating/correcting a number: "not 10", "10 illa", "10 nahi"
    if re.search(r"\b(?:not|nahi|illa|illai|alla)\s*\d+\b", lower) or re.search(r"\b\d+\s*(?:days?|din|naal|naatkal|divasam)?\s*(?:not|nahi|illa|illai|alla)\b", lower):
        return True
    if re.search(r"(?:இல்லை|இல்ல|അല്ല|നഹി)\s*\d+|\d+\s*(?:நாள்|நாட்கள்|ദിവസം|days?)?\s*(?:இல்லை|இல்ல|അല്ല|നഹി)", text):
        return True

    # 3. Two different numbers mentioned in one message (e.g. 11 and 10)
    nums = re.findall(r"\b\d+\b", text)
    if len(set(nums)) >= 2:
        return True

    return False


def is_last_date_or_deadline_inquiry(text: str) -> bool:
    """
    Detects when the borrower asks 'கடைசி தேதி எப்போது?', 'last date kya hai?', 'kab tak de sakte hain?',
    or points out today's date.
    """
    lower = text.lower()
    en_triggers = [
        "last date", "akhiri tarikh", "aakhri tarikh", "aakhiri tarikh", "last tarikh",
        "deadline kya", "kab tak bhar", "kab tak pay", "kab tak कर", "grace period",
        "chivari thedi", "chivari tarikh", "chivari date", "eppati varaku", "eppudu kattali", "last thedi",
        "kadaisi thedhi", "kadaisi thedi", "last thedhi", "eppo kattanum", "eppothu kattanum"
    ]
    if any(t in lower for t in en_triggers):
        return True
    hi_triggers = [
        "लास्ट", "आख़िरी तारीख़", "आखिरी तारीख", "आखरी तारीख", "अंतिम तिथि", "अंतिम तारीख",
        "लास्ट डेट", "कब तक कर सकते", "कब तक दे सकते", "कब तक भर सकते",
        "చివరి తేదీ", "లాస్ట్ డేట్", "ఆఖరి తేదీ", "ఎప్పుడు కట్టాలి", "ఎప్పటి వరకు",
        "చివరి గడువు", "గ్రేస్ పీరియడ్", "చివరి తేది", "ఎప్పటిలోగా",
        "கடைசி தேதி", "லாஸ்ட் டேட்", "கிரேஸ் பீரியட்", "எப்போது கட்ட வேண்டும்", "எப்போ கட்டணும்", "கடைசி நாள்"
    ]
    if any(t in text for t in hi_triggers):
        return True
    # Match "पर आज तो 6 तारीख है" / "aaj to 6 tarikh hai" only when referring to a date/tarikh
    if ("आज तो" in text or "aaj to " in lower or "aaj toh " in lower or "இன்று" in text or "inniku" in lower or "innaiku" in lower) and any(
        d_word in text or d_word in lower for d_word in ["तारीख", "तारीख़", "tarikh", "tareekh", "date", "தேதி", "thedhi", "thedi"]
    ):
        return True
    return False


def _strip_negated_clauses(text: str) -> str:
    """
    Splits customer input into clauses and removes any clause containing a negation marker
    (e.g. 'I m not able to clear it today or tomorrow. I will do it after two days'
     -> keeps only 'I will do it after two days').
    """
    if not text:
        return ""
    # Neutralize polite phrases like "no problem" / "no issue" so they aren't treated as negation
    cleaned = re.sub(r"\bno\s+(?:problem|issue|worries|tension)\b", "fine", text, flags=re.IGNORECASE)
    # Separate a leading standalone "No" / "இல்லை" from a following timeframe (e.g. "No tomorrow evening" -> "No . tomorrow evening")
    cleaned = re.sub(r"^(\s*(?:um|uh|ah|oh)?\s*(?:no|nahi|illa|illai|இல்லை|இல்ல)\b)\s+", r"\1 . ", cleaned, flags=re.IGNORECASE)
    # Split on sentence punctuation, conjunctions ('but', 'however', 'aana', 'lekin'), or before a new 'I will / I can / we will / naan' clause
    parts = re.split(
        r"[.!?;,]+|\b(?:but|however|instead|rather|though|although|par|lekin|magar|aana|aanaal|ஆனால்|ஆனா)\b|(?=\b(?:i\s+will|i\s+ll|i\s+can|i\s+shall|we\s+will|we\s+can|main\s+|naan\s+|நான்\s+)\b)",
        cleaned,
        flags=re.IGNORECASE
    )
    neg_en_pat = re.compile(
        r"\b(?:not|no|never|unable|cant|cannot|wont|dont|impossible|nahi|naa|illa|illai|mudiyathu|mudiyadhu|maaten|maten|pattilla|kazhiyilla|kudaradu|kattalenu|ledu)\b|not\s+able|can\s+t|won\s+t|don\s+t",
        re.IGNORECASE
    )
    neg_native = ["முடியாது", "இல்லை", "இல்ல", "மாட்டேன்", "नहीं", "ना ", "मुश्किल", "లేదు", "కుదరదు", "కట్టలేను"]

    positive_parts = []
    for p in parts:
        p_str = p.strip()
        if not p_str:
            continue
        if neg_en_pat.search(p_str) or any(nw in p_str for nw in neg_native):
            continue
        positive_parts.append(p_str)
    return " . ".join(positive_parts)


def is_unable_today_or_negative(text: str) -> bool:
    """
    Detects when the borrower says they cannot pay today / right now, or says 'No' to paying today
    (e.g., 'ഈరోజు കట్టలేను', 'eeroju kudaradu', 'ഇന്ന് കഴിയില്ല', 'innu pattilla', 'मैं आज तो नहीं कर पाऊंगा', 'no not today').
    """
    lower = text.lower()
    unable_phrases_en = [
        "nahi kar paunga", "nahi kar paungi", "nahi ho payega", "nahi kar sakta", "nahi de पाऊंगा",
        "nahi de paunga", "nahi de sakta", "aaj nahi", "abhi nahi", "not today", "cant pay today",
        "can't pay today", "cannot pay today", "impossible today", "mushkil hai", "paise nahi",
        "salary nahi", "arrangement nahi", "baad me", "thoda time", "kuch din", "wait karo",
        "ruk jao", "problem hai", "issue hai", "dikkat hai", "tangi",
        "eeroju kattalenu", "eeroju kudaradu", "eeroju kaadu", "dabbu ledu", "paisalu levu",
        "dabulu levu", "ippudu kudaradu", "veelu kaadu", "kashtam", "kudaradu", "kattalenu",
        "inniku mudiyathu", "innaiku mudiyathu", "indru mudiyathu", "katta mudiyathu", "panam illa",
        "kaasu illa", "kasu illa", "sambalam varala", "mudiyathu", "mudiyadhu", "ippothaiku illa",
        "innu pattilla", "innu kazhiyilla", "paisa illa", "kazhiyilla", "pattilla",
        "no money", "don't have money", "dont have money", "don t have money", "don t have", "dont have",
        "cant pay", "can't pay", "can t pay", "cannot pay", "no cash", "broke",
        "not able", "unable", "not possible", "can t clear", "cant clear", "cannot clear",
        "won t be able", "wont be able", "can t do", "cant do", "cannot do"
    ]
    if any(p in lower for p in unable_phrases_en):
        return True

    unable_phrases_hi = [
        "नहीं कर पाऊंगा", "नहीं कर पाऊँगा", "नहीं कर पाऊंगी", "नहीं हो पाएगा", "नहीं कर सकता",
        "नहीं दे पाऊंगा", "नहीं दे सकता", "आज नहीं", "अभी नहीं", "आज तो नहीं", "मुश्किल है",
        "पैसे नहीं", "सैलरी नहीं", "बाद में", "थोड़ा समय", "थोड़ा टाइम", "कुछ दिन", "दिक्कत है",
        "परेशानी है", "समस्या है", "अरेंजमेंट नहीं", "हाथ तंग",
        "ఈరోజు కట్టలేను", "ఈరోజు కుదరదు", "ఈరోజు కాదు", "ఇప్పుడు డబ్బులు లేవు", "ఇప్పుడు కట్టలేను",
        "చేయలేను", "వీలు కాదు", "కుదరదు", "కష్టం", "డబ్బులు లేవు", "సమస్య ఉంది", "డబ్బుల్లేవు",
        "తర్వాత చేస్తాను", "తర్వాత కడతాను", "సమయం కావాలి",
        "இன்று முடியாது", "இன்னைக்கு முடியாது", "இன்று கட்ட முடியாது", "பணம் இல்லை", "பணமில்லை",
        "காசு இல்லை", "இப்போது முடியாது", "சம்பளம் வரவில்லை", "சம்பளம் வரல", "கஷ்டம்",
        "முடியாது", "இல்லை", "இல்ல", "கட்ட முடியாது"
    ]
    if any(p in text for p in unable_phrases_hi):
        return True

    if re.search(r"\b(no|nahi|naa|nope|ledu|kaadu|kadu|illa|illai|mudiyathu|mudiyadhu|pattilla|kazhiyilla)\b", lower) or any(w in text for w in ["नहीं", "ना", "లేదు", "కాదు", "இல்லை", "இல்ல", "முடியாது"]):
        return True
    return False


def is_positive_response(text: str) -> bool:
    # Strict refusal or negative guard: If refusal or 'nahi' detected, NEVER treat as positive!
    if is_refusal(text):
        return False

    lower = text.lower()
    neg_en = [
        "not interested", "dont want", "don't want", "no thanks", "nahi dunga",
        "nahi karunga", "nahi karuga", "nahi", "not", "never", "cant", "can't", "cannot",
        "dont have", "don't have", "don t have", "don t", "dont", "cant", "can t",
        "no money", "paisa illa", "panam illa", "kaasu illa", "kasu illa", "kashtam",
        "paise nahi", "unable", "not able", "illa", "illai", "mudiyathu", "mudiyadhu", "pattilla", "kazhiyilla"
    ]
    if any(p in lower for p in neg_en) or re.search(r"\bno\b", lower):
        return False
    if any(p in text for p in ["नहीं", "मत", "ना ", "లేదు", "వద్దు", "இல்லை", "இல்ல", "வேண்டாம்", "பணம் இல்லை", "காசு இல்லை", "முடியாது"]):
        return False

    # Delay / extension requests ("can i pay after", "pay after", "will pay after", "after 15th", "salary") are NOT positive immediate agreements!
    if any(q in lower for q in [
        "after", "later", "pay after", "will pay after", "pay you after", "can we pay after",
        "can i pay", "can we pay", "when", "how can i", "next month", "till 13", "till 13th",
        "salary", "sambalam", "shambalam", "hafta", "week", "vaaram"
    ]):
        return False

    hindi_pos = [
        "हाँ", "हां", "जी", "हाँजी", "हांजी", "बिल्कुल", "सही", "ठीक", "ओके",
        "कर दूंगा", "कर दूंगी", "भर दूंगा", "भर देंगे", "पे कर दूंगा", "भेज दो", "भेजो",
        "कर रहा", "कर रही", "भेज दीजिए",
        "అవును", "సరే", "ఓకే", "కడతాను", "కట్టేస్తాను", "చెల్లిస్తాను", "ఈరోజే కడతాను",
        "పంపించండి", "చేస్తాను", "చేసేస్తాను", "పంపు", "పంపించు", "కడతా",
        "ஆமா", "ஆமாம்", "சரி", "ஓகே", "கட்டுகிறேன்", "கட்டுறேன்", "இன்றே கட்டுகிறேன்", "இன்னைக்கே கட்டுறேன்",
        "லிங்க் அனுப்புங்க", "அனுப்புங்கள்", "அனுப்புங்க", "செய்கிறேன்", "செலுத்துகிறேன்"
    ]
    if any(w in text for w in hindi_pos):
        return True

    pos_phrases = [
        "will pay", "paying now", "paying today", "send link", "send the link", "send me the link",
        "pay now", "i will pay", "bhej do", "kar dunga", "kar denge", "ho jayega",
        "kadataanu", "kadata", "kattestanu", "chellistanu", "link pampandi", "pampinchandi",
        "katturen", "kattugiren", "kattiduren", "link anuppunga", "anuppunga", "anuppu", "adakkam", "cheyyam"
    ]
    if any(p in lower for p in pos_phrases):
        return True

    words = set(re.findall(r"[a-zA-Z]+", lower))
    return bool(words & {"yes", "yeah", "yep", "sure", "ok", "okay", "fine", "agree", "haan", "haanji", "ha", "ji", "theek", "bilkul", "avunu", "sare", "aama", "aamam", "sari", "seri", "shari"})


def is_already_paid(text: str) -> bool:
    """
    Detects when the borrower states they have already paid the EMI or that their loan/EMI was already finished/closed/completed
    (e.g., 'No, my EMI was finished or my loan was finished last month', 'I have paid all of the money', 'already paid').
    """
    lower = text.lower()
    # Guard against negations that actually negate payment/completion (not a leading "No, my loan was finished")
    neg_payment = [
        "not paid", "haven't paid", "havent paid", "have not paid", "did not pay", "didn't pay", "didnt pay",
        "not finished", "not closed", "not completed", "not cleared", "nahi diya", "nahi bhara", "nahi kiya",
        "kattala", "kattavillai", "mudiyala", "adachittilla", "kattaledu", "கட்டவில்லை", "கட்டல", "முடியவில்லை", "नहीं दिया", "नहीं भरा"
    ]
    if any(np in lower or np in text for np in neg_payment):
        return False

    phrases = [
        "already paid", "paid already", "done already", "paid yesterday", "paid today", "paid last month",
        "paid all", "paid the full", "paid full", "paid in full", "paid everything", "paid all of the money",
        "loan was finished", "loan is finished", "loan finished", "emi was finished", "emi is finished", "emi finished",
        "loan was closed", "loan is closed", "loan closed", "emi closed", "account closed", "account is closed",
        "loan completed", "loan is completed", "loan was completed", "emi completed", "loan is over", "loan was over",
        "finished last month", "closed last month", "completed last month", "cleared last month", "settled last month",
        "cleared the loan", "settled the loan", "all emi paid", "all emis paid", "no dues", "nothing is due", "nothing pending",
        "kar diya", "kar diya hai", "bhej diya", "bhar diya", "payment ho gaya",
        "pehle hi kar diya", "pay kar chuka", "जमा कर दिया", "जमा हो गया",
        "loan khatam", "emi khatam", "khatam ho gaya", "pura bhar diya", "poora bhar diya", "sara paisa de diya",
        "kattesanu", "kattesa", "chellinchanu", "ninnane kattanu",
        "payment aypoyindi", "already pay chesanu", "kattesam",
        "kattiten", "kattiyachu", "nerave kattiten", "nethu kattiten", "already kattiten",
        "kattirukken", "kattiyirukken", "already payment",
        "loan mudinjathu", "loan mudinju", "emi mudinju", "loan close aayiduchu", "fulla kattiten", "ellam kattiten", "pona maasam kattiten"
    ]
    if any(p in lower for p in phrases):
        return True

    # Combination check: (loan / emi / money / dues) + (finished / closed / completed / paid all / khatam / mudinju / kattiten)
    has_subject = bool(re.search(r"\b(?:loan|emi|emis|money|amount|dues|account|installment)\b", lower))
    has_completion = bool(re.search(r"\b(?:finished|closed|completed|already\s+paid|paid\s+all|paid\s+full|paid\s+last|khatam|mudinju|mudinjathu|kattiten|kattiyachu|kattirukken|kattiyirukken)\b", lower))
    if has_subject and has_completion:
        return True

    return any(p in text for p in [
        "कर दिया है", "भर दिया", "पेमेंट हो गया", "पे कर दिया", "पहले ही दे दिया", "जमा कर दिया", "लोन खत्म", "पूरा भर दिया",
        "కట్టేశాను", "చెల్లించాను", "నిన్ననే కట్టాను", "ముందే కట్టాను", "పేమెంట్ అయిపోయింది", "డబ్బులు కట్టాను", "ఆల్రెడీ పే చేశాను", "కట్టేసాను",
        "கட்டிவிட்டேன்", "கட்டிட்டேன்", "கட்டியாச்சு", "கட்டியிருக்கேன்", "கட்டிருக்கேன்", "கட்டியிருக்கிறேன்",
        "பேமெண்ட் கட்டியிருக்கேன்", "பேமெண்ட் பண்ணியிருக்கேன்", "பேமெண்ட் பண்ணிட்டேன்", "ஏற்கனவே கட்டிவிட்டேன்", "நேற்று கட்டிவிட்டேன்", "பேமெண்ட் முடிந்தது",
        "லோன் முடிந்தது", "லோன் முடிஞ்சது", "இ.எம்.ஐ முடிந்தது", "லோன் க்ளோஸ்", "முழுவதும் கட்டிவிட்டேன்", "எல்லாம் கட்டிட்டேன்", "போன மாதம் கட்டிட்டேன்"
    ])


def is_delay_promise(text: str, language: str = "en", call_type: str = "soft") -> tuple[bool, str]:
    """
    Detects if the borrower commits to a specific acceptable future date/day/time (PTP - Promise To Pay).
    Returns a clean, language-specific date string (no mixed scripts or parentheses).
    Strips negated clauses first so 'not able to clear it today or tomorrow' never matches 'tomorrow'.
    """
    lower = text.lower()
    is_ta = (str(language).lower() in ("ta", "tamil", "ta-in"))
    is_hot = (str(call_type).lower() == "hot")

    # Never treat a refusal or excessive delay (like next month / 1 week / 10 days / salary, or 2+ days in Hot Call) as an accepted PTP promise
    if is_refusal(text):
        return False, ""
    is_exc, _ = is_excessive_delay_request(text, call_type=call_type)
    if is_exc:
        return False, ""

    # Never treat an observation about today's date ("पर आज तो 6 तारीख है", "aaj 6 tarikh hai") as a PTP commitment!
    if ("आज तो" in text or "aaj to" in lower or "aaj toh" in lower) and not any(
        commit_w in text or commit_w in lower
        for commit_w in ["कर दूँगा", "कर दूंगा", "भर दूँगा", "भर दूंगा", "दे दूँगा", "दे दूंगा", "पे कर", "kar dunga", "pay kar", "bhar dunga"]
    ):
        return False, ""

    # Strip any negated clauses (e.g. "I'm not able to clear it today or tomorrow. I will do it after two days.")
    pos_text = _strip_negated_clauses(text)
    if not pos_text:
        return False, ""
    pos_lower = pos_text.lower()

    # Check specific numeric date e.g. "7 tarikh ko", "8 तारीख तक", "8-ம் தேதி", "10 தேதி"
    m_date_hi = re.search(r"\b(\d{1,2})\s*(?:தேதி|thedhi|thedi|तारीख|तारीक|tarikh|tareekh|date|వ\s*తేదీ|వ\s*తేది|తారీకు|తారీఖు|తేదీ|తేది)\b", pos_lower)
    if m_date_hi:
        day_num = int(m_date_hi.group(1))
        today_day = datetime.now().day
        max_delta = 1 if is_hot else 2
        if 0 <= day_num - today_day <= max_delta:
            if day_num == today_day and ("आज तो" in pos_text or "ఈరోజు" in pos_text or "இன்று" in pos_text or "है" in pos_text):
                return False, ""
            return True, (f"{day_num}-ம் தேதி" if is_ta else f"{day_num}th of this month")

    # Check English date within grace e.g. "13th November", "13 Nov", "12 Nov"
    MONTHS_PAT = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    m_date_en = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTHS_PAT})\b", pos_lower)
    if not m_date_en:
        m_date_en = re.search(rf"\b({MONTHS_PAT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", pos_lower)
    if m_date_en:
        d_val = m_date_en.group(1) if m_date_en.group(1).isdigit() else m_date_en.group(2)
        m_val = m_date_en.group(2).capitalize()[:3] if m_date_en.group(1).isdigit() else m_date_en.group(1).capitalize()[:3]
        day_num = int(d_val)
        today_day = datetime.now().day
        max_delta = 1 if is_hot else 2
        if 0 <= day_num - today_day <= max_delta:
            return True, f"{day_num} {m_val}"

    delay_words_ta = [
        ("tomorrow morning", "நாளை காலை"),
        ("tomorrow evening", "நாளை மாலை"),
        ("tomorrow night", "நாளை இரவு"),
        ("naalaiku morning", "நாளை காலை"),
        ("nalaiku morning", "நாளை காலை"),
        ("naalai kaalai", "நாளை காலை"),
        ("naalaiku kaalai", "நாளை காலை"),
        ("naalaiku evening", "நாளை மாலை"),
        ("nalaiku evening", "நாளை மாலை"),
        ("naalai maalai", "நாளை மாலை"),
        ("naalaiku maalai", "நாளை மாலை"),
        ("naale morning", "நாளை காலை"),
        ("naale evening", "நாளை மாலை"),
        ("kal shaam", "நாளை மாலை"),
        ("kal sham", "நாளை மாலை"),
        ("kal subah", "நாளை காலை"),
        ("kal tak", "நாளை"),
        ("repu morning", "நாளை காலை"),
        ("repu subah", "நாளை காலை"),
        ("repu evening", "நாளை மாலை"),
        ("inniku evening", "இன்று மாலை"),
        ("innaiku evening", "இன்று மாலை"),
        ("indru maalai", "இன்று மாலை"),
        ("inniku maalai", "இன்று மாலை"),
        ("innu shaam", "இன்று மாலை"),
        ("innu sham", "இன்று மாலை"),
        ("innu evening", "இன்று மாலை"),
        ("aaj shaam", "இன்று மாலை"),
        ("aaj sham", "இன்று மாலை"),
        ("today evening", "இன்று மாலை"),
        ("this evening", "இன்று மாலை"),
        ("sham ko", "இன்று மாலை"),
        ("shaam ko", "இன்று மாலை"),
        ("sham tak", "இன்று மாலை"),
        ("shaam tak", "இன்று மாலை"),
        ("tomorrow", "நாளை"),
        ("naalaiku", "நாளை"),
        ("nalaiku", "நாளை"),
        ("naalai", "நாளை"),
        ("naale", "நாளை"),
        ("kal", "நாளை"),
        ("repu", "நாளை"),
        ("evening", "இன்று மாலை"),
    ]
    if not is_hot:
        delay_words_ta.extend([
            ("naalai marunaal", "நாளை மறுநாள்"),
            ("nalai marunal", "நாளை மறுநாள்"),
            ("mattannal", "நாளை மறுநாள்"),
            ("ellundi", "நாளை மறுநாள்"),
            ("parso", "நாளை மறுநாள்"),
            ("day after tomorrow", "நாளை மறுநாள்"),
            ("2 din", "2 நாட்களில்"),
            ("2 naal", "2 நாட்களில்"),
            ("rendu naal", "2 நாட்களில்"),
            ("irandu naal", "2 நாட்களில்"),
            ("do din", "2 நாட்களில்"),
            ("two days", "2 நாட்களில்"),
            ("2 days", "2 நாட்களில்"),
            ("monday", "திங்கட்கிழமை"),
            ("somwar", "திங்கட்கிழமை"),
            ("thingal", "திங்கட்கிழமை"),
            ("tuesday", "செவ்வாய்க்கிழமை"),
            ("mangalwar", "செவ்வாய்க்கிழமை"),
            ("sevvai", "செவ்வாய்க்கிழமை"),
            ("wednesday", "புதன்கிழமை"),
            ("budhwar", "புதன்கிழமை"),
            ("budhan", "புதன்கிழமை"),
            ("thursday", "வியாழக்கிழமை"),
            ("guruwar", "வியாழக்கிழமை"),
            ("viyazhan", "வியாழக்கிழமை"),
            ("friday", "வெள்ளிக்கிழமை"),
            ("shukrawar", "வெள்ளிக்கிழமை"),
            ("velli", "வெள்ளிக்கிழமை"),
            ("saturday", "சனிக்கிழமை"),
            ("shaniwar", "சனிக்கிழமை"),
            ("sani", "சனிக்கிழமை"),
            ("sunday", "ஞாயிற்றுக்கிழமை"),
            ("raviwar", "ஞாயிற்றுக்கிழமை"),
            ("nyayiru", "ஞாயிற்றுக்கிழமை"),
        ])

    delay_words_en = [
        ("tomorrow morning", "tomorrow morning"),
        ("tomorrow evening", "tomorrow evening"),
        ("tomorrow night", "tomorrow night"),
        ("naalaiku morning", "tomorrow morning"),
        ("nalaiku morning", "tomorrow morning"),
        ("naalai kaalai", "tomorrow morning"),
        ("naalaiku kaalai", "tomorrow morning"),
        ("naalaiku evening", "tomorrow evening"),
        ("nalaiku evening", "tomorrow evening"),
        ("naalai maalai", "tomorrow evening"),
        ("naalaiku maalai", "tomorrow evening"),
        ("naale morning", "tomorrow morning"),
        ("naale evening", "tomorrow evening"),
        ("kal shaam", "tomorrow evening"),
        ("kal sham", "tomorrow evening"),
        ("kal subah", "tomorrow morning"),
        ("kal tak", "tomorrow"),
        ("repu morning", "tomorrow morning"),
        ("repu subah", "tomorrow morning"),
        ("repu evening", "tomorrow evening"),
        ("inniku evening", "this evening"),
        ("innaiku evening", "this evening"),
        ("indru maalai", "this evening"),
        ("inniku maalai", "this evening"),
        ("innu shaam", "this evening"),
        ("innu sham", "this evening"),
        ("innu evening", "this evening"),
        ("aaj shaam", "this evening"),
        ("aaj sham", "this evening"),
        ("today evening", "this evening"),
        ("this evening", "this evening"),
        ("sham ko", "this evening"),
        ("shaam ko", "this evening"),
        ("sham tak", "this evening"),
        ("shaam tak", "this evening"),
        ("tomorrow", "tomorrow"),
        ("naalaiku", "tomorrow"),
        ("nalaiku", "tomorrow"),
        ("naalai", "tomorrow"),
        ("naale", "tomorrow"),
        ("kal", "tomorrow"),
        ("repu", "tomorrow"),
        ("evening", "this evening"),
    ]
    if not is_hot:
        delay_words_en.extend([
            ("naalai marunaal", "day after tomorrow"),
            ("nalai marunal", "day after tomorrow"),
            ("mattannal", "day after tomorrow"),
            ("ellundi", "day after tomorrow"),
            ("parso", "day after tomorrow"),
            ("day after tomorrow", "day after tomorrow"),
            ("2 din", "within 2 days"),
            ("2 naal", "within 2 days"),
            ("rendu naal", "within 2 days"),
            ("irandu naal", "within 2 days"),
            ("do din", "within 2 days"),
            ("two days", "within 2 days"),
            ("2 days", "within 2 days"),
            ("monday", "Monday"),
            ("somwar", "Monday"),
            ("thingal", "Monday"),
            ("tuesday", "Tuesday"),
            ("mangalwar", "Tuesday"),
            ("sevvai", "Tuesday"),
            ("wednesday", "Wednesday"),
            ("budhwar", "Wednesday"),
            ("budhan", "Wednesday"),
            ("thursday", "Thursday"),
            ("guruwar", "Thursday"),
            ("viyazhan", "Thursday"),
            ("friday", "Friday"),
            ("shukrawar", "Friday"),
            ("velli", "Friday"),
            ("saturday", "Saturday"),
            ("shaniwar", "Saturday"),
            ("sani", "Saturday"),
            ("sunday", "Sunday"),
            ("raviwar", "Sunday"),
            ("nyayiru", "Sunday"),
        ])

    word_list = delay_words_ta if is_ta else delay_words_en
    for k, v in word_list:
        if re.search(rf"\b{re.escape(k)}\b", pos_lower):
            return True, v

    hi_native_ta = [
        ("இன்று மாலை", "இன்று மாலை"),
        ("இன்னைக்கு சாயங்காலம்", "இன்று மாலை"),
        ("நாளை காலை", "நாளை காலை"),
        ("நாளைக்கு காலை", "நாளை காலை"),
        ("நாளை மாலை", "நாளை மாலை"),
        ("நாளைக்கு சாயங்காலம்", "நாளை மாலை"),
        ("நாளைக்கு", "நாளை"),
        ("நாளை", "நாளை"),
        ("आज शाम", "இன்று மாலை"),
        ("कल सुबह", "நாளை காலை"),
        ("कल शाम", "நாளை மாலை"),
        ("कल", "நாளை"),
    ]
    if not is_hot:
        hi_native_ta.extend([
            ("நாளை மறுநாள்", "நாளை மறுநாள்"),
            ("இரண்டு நாள்", "2 நாட்களில்"),
            ("ரெண்டு நாள்", "2 நாட்களில்"),
            ("2 நாள்", "2 நாட்களில்"),
            ("2 நாட்கள்", "2 நாட்களில்"),
            ("திங்கட்கிழமை", "திங்கட்கிழமை"),
            ("செவ்வாய்க்கிழமை", "செவ்வாய்க்கிழமை"),
            ("புதன்கிழமை", "புதன்கிழமை"),
            ("வியாழக்கிழமை", "வியாழக்கிழமை"),
            ("வெள்ளிக்கிழமை", "வெள்ளிக்கிழமை"),
            ("சனிக்கிழமை", "சனிக்கிழமை"),
            ("ஞாயிற்றுக்கிழமை", "ஞாயிற்றுக்கிழமை"),
            ("परसों", "நாளை மறுநாள்"),
            ("दो दिन", "2 நாட்களில்"),
        ])

    hi_native_en = [
        ("இன்று மாலை", "this evening"),
        ("இன்னைக்கு சாயங்காலம்", "this evening"),
        ("நாளை காலை", "tomorrow morning"),
        ("நாளைக்கு காலை", "tomorrow morning"),
        ("நாளை மாலை", "tomorrow evening"),
        ("நாளைக்கு சாயங்காலம்", "tomorrow evening"),
        ("நாளைக்கு", "tomorrow"),
        ("நாளை", "tomorrow"),
        ("आज शाम", "this evening"),
        ("कल सुबह", "tomorrow morning"),
        ("कल शाम", "tomorrow evening"),
        ("कल", "tomorrow"),
    ]
    if not is_hot:
        hi_native_en.extend([
            ("நாளை மறுநாள்", "day after tomorrow"),
            ("இரண்டு நாள்", "within 2 days"),
            ("ரெண்டு நாள்", "within 2 days"),
            ("2 நாள்", "within 2 days"),
            ("2 நாட்கள்", "within 2 days"),
            ("திங்கட்கிழமை", "Monday"),
            ("செவ்வாய்க்கிழமை", "Tuesday"),
            ("புதன்கிழமை", "Wednesday"),
            ("வியாழக்கிழமை", "Thursday"),
            ("வெள்ளிக்கிழமை", "Friday"),
            ("சனிக்கிழமை", "Saturday"),
            ("ஞாயிற்றுக்கிழமை", "Sunday"),
            ("परसों", "day after tomorrow"),
            ("दो दिन", "within 2 days"),
        ])

    native_list = hi_native_ta if is_ta else hi_native_en
    for k, v in native_list:
        if k in pos_text:
            return True, v

    return False, ""


def is_amount_or_loan_inquiry(text: str) -> bool:
    """Detects if borrower asks 'kitna amount hai?', 'konsa loan?', 'kitni emi hai?', 'charges kya hai?', 'evvalavu kattanum?'"""
    lower = text.lower()
    q_words_en = [
        "kitna", "kitni", "amount", "emi kitni", "konsa loan", "kaunsa loan", "which loan",
        "how much", "bounce charge", "penalty", "late fee", "due date kya", "kab due",
        "enta", "enta kattali", "emi enta", "ae loan", "ye loan", "amount enta", "charges enta",
        "evvalavu", "evlo", "evalo", "evlo kattanum", "entha loan", "endha loan", "charge evlo", "ethra"
    ]
    if any(q in lower for q in q_words_en):
        return True
    q_words_hi = [
        "कितना", "कितनी", "कितने", "अमाउंट", "पैसे कितने", "कौन सा लोन", "कौनसा लोन", "किस्त कितनी", "ईएमआई कितनी", "चार्ज", "पेनल्टी",
        "ఎంత", "ఎంత కట్టాలి", "ఈఎంఐ ఎంత", "ఏ లోన్", "ఏమి లోన్", "ఏ లోను", "పెనాల్టీ ఎంత", "ఛార్జీలు ఎంత", "ఎంత అమౌంట్",
        "எவ்வளவு", "எவ்ளோ", "எவ்வளவு கட்ட வேண்டும்", "எவ்வளவு கட்டணும்", "எந்த லோன்", "என்ன லோன்", "தொகை எவ்வளவு", "சார்ஜ் எவ்வளவு", "அபராதம் எவ்வளவு"
    ]
    return any(q in text for q in q_words_hi)


def is_payment_mode_inquiry(text: str) -> bool:
    """Detects if borrower asks how to pay or mentions a payment method ('kaise karu', 'phonepe', 'gpay', 'cash', 'eppadi kattanum')."""
    lower = text.lower()
    modes_en = [
        "kaise pay", "kaise karu", "how to pay", "gpay", "google pay", "phonepe", "paytm", "upi", "link bhej", "whatsapp", "cash", "branch",
        "ela pay", "ela kattali", "link pampandi", "pampandi",
        "eppadi kattanum", "epdi kattanum", "eppadi pay", "link anuppunga", "link anuppu"
    ]
    if any(m in lower for m in modes_en):
        return True
    modes_hi = [
        "कैसे करूं", "कैसे पे", "गूगल पे", "फोनपे", "पेटीएम", "यूपीआई", "लिंक भेज", "वॉट्सऐप", "कैश",
        "ఎలా కట్టాలి", "ఎలా పే చేయాలి", "యూపీఐ", "లింక్ పంపండి", "వాట్సాప్",
        "எப்படி கட்ட வேண்டும்", "எப்படி கட்டணும்", "எப்படி பே", "லிங்க் அனுப்புங்க", "வாட்ஸ்அப்", "யுபிஐ", "யு.பி.ஐ"
    ]
    return any(m in text for m in modes_hi)


def is_loan_or_vehicle_dispute(text: str) -> bool:
    """
    Detects when the borrower disputes ever taking the loan or buying the vehicle/property,
    or mentions filing a complaint / fraud / wrong person
    (e.g., 'நான் லோன் எடுக்கவில்லை', 'naan edukala', 'complaint', 'fraud').
    """
    lower = text.lower()
    dispute_phrases_en = [
        "gadi to kharidi nahi", "gaadi to kharidi nahi", "gadi nahi kharidi", "gaadi nahi kharidi",
        "konsi gadi", "kaunsi gaadi", "loan nahi liya", "loan to liya hi nahi", "maine nahi liya",
        "maine to kharidi nahi", "wrong number", "fraud", "complain", "complaint", "shikayat",
        "nenu teesukoledu", "bandi teesukoledu", "gadi teesukoledu", "loan teesukoledu",
        "naaku sambandham ledu", "theesukoledu", "teesukoledhu",
        "naan edukala", "naan edukkavillai", "loan edukala", "vandi vaangala", "vandi vangala",
        "enakku theriyathu", "pugaar"
    ]
    if any(p in lower for p in dispute_phrases_en):
        return True

    dispute_phrases_hi = [
        "गाड़ी तो खरीदी नहीं", "गाड़ी नहीं खरीदी", "कौन सी गाड़ी", "कौनसी गाड़ी", "खरीदी नहीं",
        "लोन नहीं लिया", "लोन तो लिया ही नहीं", "मैंने नहीं लिया", "मैंने तो खरीदी नहीं",
        "हमें गाड़ी में आप पता नहीं", "गाड़ी का पता नहीं", "शिकायत", "कम्प्लेन", "कंपलेन", "फ्रॉड",
        "నేను ఏ బండి తీసుకోలేదు", "బండి తీసుకోలేదు", "వాహనం తీసుకోలేదు", "లోన్ తీసుకోలేదు",
        "నేను ఏ లోనూ తీసుకోలేదు", "నాకు సంబంధం లేదు", "ఫిర్యాదు", "కంప్లైంట్", "ఫ్రాడ్", "తీసుకోలేదు",
        "நான் லோன் எடுக்கவில்லை", "நான் லோன் எடுக்கல", "நான் வண்டி வாங்கவில்லை", "வண்டி வாங்கல",
        "புகார்", "மோசடி", "தவறான எண்", "எனக்கு தெரியாது", "எடுக்கவில்லை", "வாங்கவில்லை"
    ]
    if any(p in text for p in dispute_phrases_hi):
        return True

    # Robust combinations: asset word + negative action
    has_asset = any(w in text or w in lower for w in ["வண்டி", "லோன்", "வாகனம்", "bandi", "vandi", "gaadi", "gadi", "loan"])
    has_neg_action = any(w in text or w in lower for w in ["வாங்கவில்லை", "வாங்கல", "எடுக்கவில்லை", "எடுக்கல", "தெரியாது", "edukala", "vaangala", "vangala", "nahi liya", "nahi kharidi"])
    if has_asset and has_neg_action:
        return True

    return False


def is_requesting_english(text: str) -> bool:
    """
    Detects when borrower requests to speak in English, or states they don't know Tamil,
    or speaks in Hindi (since Orange Finance is strictly Tamil & English only).
    """
    lower = text.lower()
    # English / Tanglish / Hinglish triggers
    en_triggers = [
        "english", "inglis", "talk in english", "speak in english", "speak english",
        "talk english", "in english", "can we talk in english", "can you speak in english",
        "can i speak in english", "can i talk in english", "switch to english", "english please",
        "dont know tamil", "don't know tamil", "do not know tamil", "no tamil",
        "cant understand tamil", "can't understand tamil", "not know tamil",
        "tamil nahi", "tamil nahi aati", "tamil nahi aata", "tamil naahi",
        "tamil theriyathu", "tamil theriyadhu", "tamil puriyala", "tamil puriyathu", "tamil varathu",
        "english la pesunga", "english la pesu", "englishla pesunga",
        "dont know malayalam", "don't know malayalam", "no malayalam",
        "dont know telugu", "don't know telugu", "no telugu"
    ]
    if any(p in lower for p in en_triggers):
        return True

    # Devanagari script triggers (Hindi or transliterated English)
    hi_triggers = [
        "इंग्लिश", "अंग्रेजी", "अंग्रेज़ी", "इंग्लिस",
        "तमिल नहीं आती", "तमिल नहीं", "तमिल ना",
        "मलयालम नहीं आती", "मलयालम नहीं", "मलयालम ना",
        "तेलुगु नहीं आती", "तेलगू नहीं आती", "तेलुगु नहीं", "तेलगू नहीं",
        "टॉक इन इंग्लिश", "स्पीक इन इंग्लिश", "कैन वी टॉक इन इंग्लिश", "कैन मी टॉक इन इंग्लिश",
        "हिंदी में बात कर सकते हो", "हिंदी में बात करो", "हिंदी आती है", "हिंदी बोलो", "हिंदी"
    ]
    if any(p in text for p in hi_triggers):
        return True

    # Tamil script triggers indicating borrower wants English / doesn't know Tamil
    ta_triggers = [
        "தமிழ் தெரியாது", "தமிழ் புரியவில்லை", "தமிழ் புரியல", "தமிழ் பேசத் தெரியாது", "எனக்கு தமிழ் தெரியாது", "தமிழ் வராது",
        "இங்கிலீஷ்", "இங்கிலிஷ்", "இங்கிலீஸ்", "இங்கிலிஸ்", "ஆங்கிலம்", "ஆங்கிலத்தில்", "டாக் இன்", "ஸ்பீக் இன்",
        "ஆங்கிலத்தில் பேசுங்கள்", "ஆங்கிலத்தில் பேசுங்க", "இங்கிலீஷ்ல பேசுங்க", "இங்கிலீஷில் பேசுங்கள்"
    ]
    if any(p in text for p in ta_triggers):
        return True

    return False


def is_requesting_tamil(text: str) -> bool:
    """
    Detects when borrower requests to speak in Tamil.
    """
    lower = text.lower()
    ta_triggers = [
        "tamil la pesunga", "tamilla pesunga", "tamil la pesu", "tamil please", "speak in tamil",
        "talk in tamil", "speak tamil", "talk tamil", "in tamil", "tamil only"
    ]
    if any(p in lower for p in ta_triggers):
        return True
    ta_script_triggers = [
        "தமிழில் பேசுங்கள்", "தமிழில் பேசுங்க", "தமிழ்ல பேசுங்க", "தமிழ் பேசுங்கள்", "தமிழ் ப்ளீஸ்", "தமிழில்"
    ]
    if any(p in text for p in ta_script_triggers):
        return True
    return False


# Alias for backward compatibility
is_requesting_malayalam = is_requesting_tamil


def is_requesting_telugu(text: str) -> bool:
    """
    Detects when borrower requests to speak in Telugu.
    """
    lower = text.lower()
    te_triggers = [
        "telugu lo matladu", "telugu lo matladandi", "telugu please", "speak in telugu",
        "talk in telugu", "speak telugu", "talk telugu", "in telugu", "telugu only"
    ]
    if any(p in lower for p in te_triggers):
        return True
    te_script_triggers = [
        "తెలుగులో మాట్లాడండి", "తెలుగులో మాట్లాడు", "తెలుగు మాట్లాడండి", "తెలుగు ప్లీజ్"
    ]
    if any(p in text for p in te_script_triggers):
        return True
    return False


# =========================================================
# ORANGE RETAIL FINANCE CONVERSATIONAL AI AGENT
# =========================================================

class OrangeFinanceAgent:
    """
    Intelligent Multilingual Voice Agent for Orange Retail Finance India Pvt Ltd (ORFIL).
    Handles 2 distinct collection workflows:
      1. Soft Call: Polite, empathetic courtesy reminder for upcoming/due EMIs (Female Voice: 'priya').
      2. Hot Call: Firm, urgent, escalation demand for overdue delinquent accounts (Male Voice: 'kabir').
    """

    def __init__(
        self,
        name: str = "Borrower",
        phone: str = "",
        loan_id: str | None = None,
        loan_type: str | None = "Two Wheeler Loan",
        emi_amount: int | float | None = 4850,
        due_date: str | None = "05 November",
        overdue_days: int = 0,
        cibil_score: int = 740,
        call_type: str = "soft",  # "soft" vs "hot"
        lead_id: int | None = None,
        **kwargs
    ):
        self.name = name or "Customer"
        self.phone = phone or ""
        self.loan_id = loan_id or "ORFIL-TW-94812"
        self.loan_type = loan_type or "Two Wheeler Loan"
        self.emi_amount = int(emi_amount) if emi_amount else 4850
        self.call_type = (call_type or "soft").lower()
        if self.call_type not in ("soft", "hot"):
            self.call_type = "hot" if (overdue_days and int(overdue_days) > 0) else "soft"
        if self.call_type == "hot":
            self.overdue_days = int(overdue_days) if (overdue_days and int(overdue_days) > 0) else 15
            self.cibil_score = int(cibil_score) if (cibil_score and int(cibil_score) < 700) else 610
            self.due_date = due_date or "22 Oct 2026"
        else:
            self.overdue_days = int(overdue_days) if overdue_days is not None else 0
            self.cibil_score = int(cibil_score) if cibil_score else 740
            self.due_date = normalize_soft_due_date(due_date)
        self.lead_id = lead_id

        # Compatibility attributes for callers expecting product_name / default_address
        self.product_name = kwargs.get("product_name") or self.loan_type
        self.default_address = kwargs.get("default_address") or ""

        # Voice Speaker Assignment
        # Soft Call: Female voice (priya) - gentle, polite, empathetic
        # Hot Call: Male voice (kabir) - authoritative, firm, urgent recovery tone
        self.speaker = "priya" if self.call_type == "soft" else "kabir"

        self.state = "greeting"
        # Language preference: Strictly Tamil (ta) or English (en) for Orange Finance
        lang_arg = kwargs.get("language") or kwargs.get("preferred_language") or "ta"
        self.current_language = "en" if str(lang_arg).lower() in ("en", "english", "en-in") else "ta"
        self.messages = []
        self.payment_commitment_date = None
        self.payment_mode_preference = None
        self.last_requested_delay_en = None
        self.last_requested_delay_ta = None
        self.turn_count = 0

    def _save_db(self, **kwargs):
        if self.lead_id:
            kwargs["notes"] = json.dumps(self.messages, ensure_ascii=False)
            if self.payment_commitment_date:
                kwargs["payment_commitment_date"] = self.payment_commitment_date
            if self.payment_mode_preference:
                kwargs["payment_mode_preference"] = self.payment_mode_preference
            update_lead_db(self.lead_id, **kwargs)

    @classmethod
    def build_greeting(
        cls,
        name: str = "Borrower",
        loan_type: str = "Two Wheeler Loan",
        emi_amount: int | float = 4850,
        due_date: str = "06 Nov 2026",
        overdue_days: int = 0,
        call_type: str = "soft",
        language: str = "ta",
        **kwargs
    ) -> str:
        c_type = (call_type or "soft").lower()
        if c_type not in ("soft", "hot"):
            c_type = "hot" if (overdue_days and int(overdue_days) > 0) else "soft"
        amt = int(emi_amount) if emi_amount else 4850
        ov_days = int(overdue_days) if overdue_days is not None else 0
        lang = "en" if str(language).lower() in ("en", "english", "en-in") else "ta"

        if c_type == "soft":
            if lang == "ta":
                return (
                    f"வணக்கம் {name}, நான் ஆரஞ்சு ரீடெய்ல் பைனான்ஸில் இருந்து பேசுகிறேன். "
                    f"உங்கள் ₹{amt:,} லோன் இ.எம்.ஐ இன்று கட்ட வேண்டியுள்ளது. சிபில் ஸ்கோரைப் பாதுகாக்க இன்று கட்ட முடியுமா?"
                )
            else:
                return (
                    f"Hello {name} ji, calling from Orange Retail Finance. "
                    f"Your ₹{amt:,} loan EMI is due today. Will you be able to pay it today to protect your CIBIL score?"
                )
        else:
            ov_effective = ov_days if ov_days > 0 else 15
            if lang == "ta":
                return (
                    f"{name}, நான் ஆரஞ்சு ரீடெய்ல் பைனான்ஸ் ரிகவரியில் இருந்து பேசுகிறேன். "
                    f"உங்கள் ₹{amt:,} லோன் இ.எம்.ஐ {ov_effective} நாட்களாக நிலுவையில் உள்ளது. இதை இப்போது எப்படி கிளியர் செய்கிறீர்கள்?"
                )
            else:
                return (
                    f"{name}, this is Orange Retail Finance Recovery. "
                    f"Your ₹{amt:,} loan EMI is overdue by {ov_effective} days. How are you clearing this right now?"
                )

    # =====================================================
    # START CONVERSATION (Turn 0)
    # =====================================================
    def start(self) -> str:
        self.state = "greeting"
        greeting = self.build_greeting(
            name=self.name,
            loan_type=self.loan_type,
            emi_amount=self.emi_amount,
            due_date=self.due_date,
            overdue_days=self.overdue_days,
            call_type=self.call_type,
            language=self.current_language
        )
        self.messages.append({"role": "assistant", "content": greeting})
        self._save_db()
        return greeting

    # =====================================================
    # PROCESS CUSTOMER RESPONSE
    # =====================================================
    def process(self, customer_text: str) -> str:
        self.turn_count += 1
        if self.state == "closed":
            if self.current_language == "ta":
                return "ஆரஞ்சு ரீடெய்ல் பைனான்ஸுடன் பேசியதற்கு நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
            return "Thank you for speaking with Orange Retail Finance, have a good day! [CALL_END]"

        if not customer_text or not customer_text.strip():
            if self.current_language == "ta":
                return "மன்னிக்கவும், நீங்கள் சொன்னது தெளிவாகக் கேட்கவில்லை. தயவுசெய்து மீண்டும் சொல்ல முடியுமா?"
            return "Pardon me, could you please repeat that?"

        display_input = re.sub(r"\s+", " ", re.sub(r"[\u0A00-\u0A7F]+", "", customer_text)).strip()
        cleaned_input = normalize_transcript(customer_text)
        lower_input = cleaned_input.lower()

        # =================================================
        # EXPLICIT LANGUAGE SWITCH HANDLERS (PRIORITY 1)
        # =================================================
        if is_requesting_english(customer_text):
            self.current_language = "en"
            self.messages.append({"role": "user", "content": display_input})
            if self.call_type == "soft":
                self.state = "soft_intro"
                reply = (
                    f"Sure, let's speak in English. {self.name} ji, your ₹{self.emi_amount:,} loan EMI is due today. "
                    f"Will you be clearing it today via UPI?"
                )
            else:
                self.state = "hot_consequence_demand"
                reply = (
                    f"Sure, let's speak in English. {self.name}, your ₹{self.emi_amount:,} loan EMI is overdue by {self.overdue_days} days. "
                    f"Will you clear it right now via UPI link, or by this evening?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="follow_up_required" if self.call_type == "soft" else "escalated")
            return reply

        if is_requesting_tamil(customer_text):
            self.current_language = "ta"
            self.messages.append({"role": "user", "content": display_input})
            if self.call_type == "soft":
                self.state = "soft_intro"
                reply = (
                    f"நிச்சயமாக, தமிழில் பேசலாம். {self.name}, உங்கள் ₹{self.emi_amount:,} லோன் இ.எம்.ஐ இன்று கட்ட வேண்டியுள்ளது. "
                    f"இன்றே யு.பி.ஐ மூலம் கட்ட முடியுமா?"
                )
            else:
                self.state = "hot_consequence_demand"
                reply = (
                    f"நிச்சயமாக, தமிழில் பேசலாம். {self.name}, உங்கள் ₹{self.emi_amount:,} லோன் இ.எம்.ஐ {self.overdue_days} நாட்களாக நிலுவையில் உள்ளது. "
                    f"இப்போதே யு.பி.ஐ மூலம் கட்டுகிறீர்களா அல்லது இன்று மாலையா?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="follow_up_required" if self.call_type == "soft" else "escalated")
            return reply

        # =================================================
        # GENERAL DYNAMIC LANGUAGE DETECTION (PRIORITY 2)
        # =================================================
        has_tamil_script = bool(re.search(r"[\u0B80-\u0BFF]", customer_text))
        has_tamil_rom = any(
            tw in lower_input for tw in [
                "aama", "aamam", "sari", "seri", "naalaiku", "nalaiku", "naalai", "inniku", "innaiku", "indru",
                "katturen", "kattugiren", "kattamaaten", "mudiyathu", "mudiyadhu", "panam", "kaasu", "kasu",
                "illai", "illa", "theriyathu", "naan", "edukala", "vaangala", "anuppunga", "vaaram"
            ]
        )

        if has_tamil_script or has_tamil_rom:
            self.current_language = "ta"
        elif bool(re.search(r"[a-zA-Z]", customer_text)) or bool(re.search(r"[\u0900-\u097F]", customer_text)):
            self.current_language = "en"

        self.messages.append({"role": "user", "content": display_input})

        # =================================================
        # BRANCH 1: SOFT CALL CONVERSATIONAL LOGIC
        # =================================================
        if self.call_type == "soft":
            return self._process_soft_call(customer_text, cleaned_input, lower_input)

        # =================================================
        # BRANCH 2: HOT CALL CONVERSATIONAL LOGIC
        # =================================================
        return self._process_hot_call(customer_text, cleaned_input, lower_input)

    # -----------------------------------------------------
    # SOFT CALL HANDLER (Empathetic, Multi-Turn PTP & Link Flow)
    # Inspired by CRED / Bajaj Finance / Skit.ai NBFC Voice Flows
    # -----------------------------------------------------
    def _process_soft_call(self, raw_text: str, cleaned_text: str, lower_text: str) -> str:
        today_en, today_ta = get_today_str_en_ta()
        grace_en, grace_ta = get_grace_deadline_en_ta(days_ahead=2)

        # 1. Outright refusal
        if is_refusal(cleaned_text):
            self.state = "closed"
            self.payment_commitment_date = "Refused / Next Month"
            if self.current_language == "ta":
                reply = (
                    f"{self.name}, பணம் கட்டத் தவறினால் ₹500 பவுன்ஸ் சார்ஜ் மற்றும் சிபில் ஸ்கோர் குறையும். "
                    f"பேமெண்ட் லிங்க் வாட்ஸ்அப்பில் அனுப்பப்பட்டுள்ளது, தயவுசெய்து கட்டுங்கள். நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"{self.name} ji, non-payment will trigger a ₹500 bounce fee and CIBIL downgrade. "
                    f"Payment link is sent to your WhatsApp—please clear it. Thank you. [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="refused")
            return reply

        # 2. Already paid / Loan finished or closed
        if self.state == "already_paid_verification" or is_already_paid(cleaned_text):
            if self.state == "already_paid_verification":
                self.state = "closed"
                self.payment_commitment_date = "Loan Closure / Payment Verification"
                if self.current_language == "ta":
                    reply = (
                        f"புரிந்தது {self.name}. உங்கள் கணக்கில் லோன் வெரிஃபிகேஷன் பதிவு செய்யப்பட்டுள்ளது. "
                        f"தயவுசெய்து பேமெண்ட் ரசீது அல்லது என்.ஓ.சி-யை வாட்ஸ்அப்பில் அனுப்புங்கள். ஆரஞ்சு ரீடெய்ல் பைனான்ஸுடன் பேசியதற்கு நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Understood, {self.name} ji. I have logged a loan closure verification request on your account. "
                        f"Please share your payment proof or NOC on our WhatsApp support so we can update your status. "
                        f"Thank you for speaking with Orange Retail Finance, have a great day! [CALL_END]"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="paid", payment_commitment_date=self.payment_commitment_date)
                return reply

            self.state = "already_paid_verification"
            if self.current_language == "ta":
                reply = (
                    f"{self.name}, எங்கள் சிஸ்டத்தில் இன்னும் ₹{self.emi_amount:,} நிலுவையில் காட்டுகிறது. "
                    f"நீங்கள் ஏற்கனவே லோனை முடித்திருந்தால், சரிபார்க்க பேமெண்ட் ரசீது அல்லது என்.ஓ.சி-யை எங்கள் வாட்ஸ்அப்பில் அனுப்ப முடியுமா?"
                )
            else:
                reply = (
                    f"{self.name} ji, our system still shows ₹{self.emi_amount:,} pending on your loan account. "
                    f"If your loan was already finished or paid, could you please share the payment receipt or NOC on our WhatsApp support for verification?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="paid")
            return reply

        # 3. Dispute
        if self.state == "dispute_investigation" or is_loan_or_vehicle_dispute(cleaned_text):
            self.state = "closed"
            self.payment_commitment_date = f"Dispute Ticket DISP-{self.loan_id}"
            if self.current_language == "ta":
                reply = (
                    f"புரிந்தது {self.name}. இந்த லோன் குறித்து புகார் பதிவு செய்யப்பட்டுள்ளது. "
                    f"தயவுசெய்து எங்கள் வாட்ஸ்அப்பில் ஒரு குறுஞ்செய்தி அனுப்புங்கள். நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"Understood {self.name} ji. I am logging a dispute ticket for this loan. "
                    f"Please send a brief written message on our support WhatsApp. Have a good day! [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="disputed", payment_commitment_date=self.payment_commitment_date)
            return reply

        # 4. Committed specific acceptable date (e.g. tomorrow, 12th)
        is_delay, promised_date = is_delay_promise(cleaned_text, language=self.current_language)
        if is_delay:
            self.state = "link_dispatch"
            self.payment_commitment_date = promised_date
            if self.current_language == "ta":
                reply = (
                    f"சரி {self.name}, {promised_date} சிஸ்டத்தில் பதிவு செய்யப்பட்டது. "
                    f"இப்போதே உங்கள் வாட்ஸ்அப்பிற்கு யு.பி.ஐ லிங்க் அனுப்பட்டுமா?"
                )
            else:
                reply = (
                    f"Noted for {promised_date}, {self.name} ji. "
                    f"Shall I send the UPI payment link on your WhatsApp right now?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="promised_to_pay", payment_commitment_date=promised_date)
            return reply

        # 5. Customer offers partial payment
        partial_match = re.search(r"\b(\d{3,5})\b", cleaned_text)
        has_partial_words = any(w in cleaned_text or w in lower_text for w in [
            "ஆயிரம்", "இரண்டாயிரம்", "பாதி", "கொஞ்சம்", "மட்டும்", "hazar", "thousand", "half", "partial", "sirf"
        ])
        if (partial_match or has_partial_words) and any(w in cleaned_text or w in lower_text for w in ["இருக்கு", "தருகிறேன்", "கட்டுகிறேன்", "கட்டுறேன்", "உள்ளது", "can pay", "can i pay", "will pay", "only have", "mere paas", "pay part"]):
            self.state = "closed"
            partial_str = f"₹{partial_match.group(1)}" if partial_match else f"₹{max(1000, (self.emi_amount // 200) * 100):,}"
            self.payment_commitment_date = f"Partial {partial_str} Today"
            if self.current_language == "ta":
                reply = (
                    f"மிக்க நன்றி {self.name}! சிபில் ஸ்கோரைப் பாதுகாக்க {partial_str} இன்று வாட்ஸ்அப் லிங்க் மூலம் கட்டுங்கள், "
                    f"மீதித் தொகையை {grace_ta}-க்குள் கிளியர் செய்யுங்கள். நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"Thank you {self.name} ji! Pay {partial_str} today via WhatsApp UPI link to protect your CIBIL score, "
                    f"and clear the remainder by {grace_en}. Have a great day! [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="promised_to_pay", payment_commitment_date=f"Partial {partial_str} Today")
            return reply

        # 6. Customer confirms link or agrees to pay (today or within proposed grace period)
        if is_positive_response(cleaned_text):
            prev_state = self.state
            self.state = "closed"
            self.payment_mode_preference = "WhatsApp UPI Link"
            if prev_state in ("negotiate_ptp_date", "negotiate_ptp_insist"):
                self.payment_commitment_date = f"By {grace_en}"
                if self.current_language == "ta":
                    reply = (
                        f"மிக்க நன்றி {self.name}! வாட்ஸ்அப்பில் யு.பி.ஐ லிங்க் அனுப்பப்பட்டுள்ளது, ₹500 சார்ஜைத் தவிர்க்க {grace_ta}-க்குள் கட்டுங்கள். "
                        f"ஆரஞ்சு ரீடெய்ல் பைனான்ஸுடன் பேசியதற்கு நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Thank you {self.name} ji! I have sent the WhatsApp UPI link right away—please clear it by {grace_en} to avoid the ₹500 charge. "
                        f"Thank you for speaking with Orange Retail Finance, have a wonderful day! [CALL_END]"
                    )
            elif prev_state == "link_dispatch":
                if self.current_language == "ta":
                    reply = (
                        f"மிக்க நன்றி {self.name}! பாதுகாப்பான பேமெண்ட் லிங்க் உங்கள் வாட்ஸ்அப்பிற்கு அனுப்பப்பட்டுள்ளது. "
                        f"ஆரஞ்சு ரீடெய்ல் பைனான்ஸுடன் பேசியதற்கு நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Thank you {self.name} ji! A secure payment link has been dispatched to your WhatsApp. "
                        f"Thank you for speaking with Orange Retail Finance, have a wonderful day! [CALL_END]"
                    )
            else:
                self.payment_commitment_date = "Today"
                if self.current_language == "ta":
                    reply = (
                        f"மிக்க நன்றி {self.name}! இன்றே கட்டுவதற்கான பேமெண்ட் லிங்க் உங்கள் வாட்ஸ்அப்பில் அனுப்பப்பட்டுள்ளது. "
                        f"ஆரஞ்சு ரீடெய்ல் பைனான்ஸுடன் பேசியதற்கு நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Thank you {self.name} ji! A secure payment link to pay today has been sent on your WhatsApp. "
                        f"Thank you for speaking with Orange Retail Finance, have a wonderful day! [CALL_END]"
                    )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="promised_to_pay", payment_commitment_date=self.payment_commitment_date, payment_mode_preference="WhatsApp UPI Link")
            return reply

        # 7. Customer asks about consequences or bounce fees
        if is_consequences_inquiry(cleaned_text):
            self.state = "negotiate_ptp_date"
            if self.current_language == "ta":
                reply = (
                    f"{grace_ta}-க்குள் கட்டவில்லை என்றால் ₹500 பவுன்ஸ் சார்ஜ் விதிக்கப்படும் மற்றும் சிபில் ஸ்கோர் குறையும். "
                    f"இதைத் தவிர்க்க {grace_ta}-க்குள் கட்ட முடியுமா?"
                )
            else:
                reply = (
                    f"If not cleared by {grace_en}, a ₹500 bounce fee will apply and your CIBIL score will drop. "
                    f"Can you clear this before {grace_en} to avoid charges?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="follow_up_required")
            return reply

        # 8. Customer asks about EMI or loan amount
        if is_amount_or_loan_inquiry(cleaned_text):
            if self.current_language == "ta":
                reply = (
                    f"{self.name}, உங்கள் லோன் இ.எம்.ஐ ₹{self.emi_amount:,} ஆகும், இன்று {today_ta} கட்ட வேண்டியுள்ளது. "
                    f"இன்றே யு.பி.ஐ மூலம் கட்ட முடியுமா?"
                )
            else:
                reply = (
                    f"{self.name} ji, your loan EMI is ₹{self.emi_amount:,}, due today on {today_en}. "
                    f"Would you like to clear it today via UPI?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db()
            return reply

        # 9. Customer asks for delay (1 week / 3 days / 15 Nov / salary) OR says no money / cannot pay today
        is_exc, exc_type = is_excessive_delay_request(cleaned_text)
        is_unable = is_unable_today_or_negative(cleaned_text)
        is_deadline = is_last_date_or_deadline_inquiry(cleaned_text)

        if is_exc or is_unable or is_deadline:
            target_en, target_ta = extract_customer_specified_date(cleaned_text)
            has_grace_refusal = any(w in lower_text for w in [
                "till 13", "till 13th", "13 piragu", "13th piragu", "13 nov piragu",
                "after 13", "not till 13", "not before 13"
            ])

            if has_grace_refusal or self.state == "negotiate_ptp_insist":
                # Tier 3: Customer explicitly cannot pay within grace -> Log post-grace target date & close politely
                self.state = "closed"
                date_en = target_en if target_en != "an extended date" else "your requested date"
                date_ta = target_ta if target_ta != "கூடுதல் அவகாசம்" else "நீங்கள் கேட்ட தேதி"
                self.payment_commitment_date = f"{date_en} (Post-Grace)"
                if self.current_language == "ta":
                    reply = (
                        f"புரிந்தது {self.name}, {date_ta} சிஸ்டத்தில் பதிவு செய்யப்பட்டது. "
                        f"ஆனால் {grace_ta}-க்கு பிறகு ₹500 பவுன்ஸ் சார்ஜ் விதிக்கப்படும். "
                        f"பேமெண்ட் லிங்க் வாட்ஸ்அப்பில் அனுப்பப்பட்டுள்ளது. நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Understood {self.name} ji, I have logged {date_en} in our system. "
                        f"Please note that a ₹500 bounce charge will apply after {grace_en}. "
                        f"The payment link is sent to your WhatsApp. Have a good day! [CALL_END]"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="promised_to_pay", payment_commitment_date=self.payment_commitment_date)
                return reply

            elif self.state == "negotiate_ptp_date":
                # Tier 2: Customer persists after first proposal -> Warn about grace cutoff & bounce charge
                self.state = "negotiate_ptp_insist"
                if self.current_language == "ta":
                    reply = (
                        f"புரிந்தது {self.name}, ஆனால் {grace_ta} வரை மட்டுமே அபராதம் இல்லாமல் கட்ட முடியும். "
                        f"அதற்குப் பிறகு ₹500 பவுன்ஸ் சார்ஜ் மற்றும் சிபில் ஸ்கோர் குறையும். {grace_ta}-க்குள் கட்ட முடியுமா?"
                    )
                else:
                    reply = (
                        f"I understand {self.name} ji, but our system allows penalty-free payment only until {grace_en}. "
                        f"After {grace_en}, a ₹500 bounce fee and CIBIL downgrade will apply. Can you manage payment by {grace_en}?"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="follow_up_required")
                return reply

            else:
                # Tier 1: First request for delay or inability -> Propose grace window
                self.state = "negotiate_ptp_date"
                if self.current_language == "ta":
                    reply = (
                        f"பரவாயில்லை {self.name}. ₹500 பவுன்ஸ் சார்ஜைத் தவிர்க்க கடைசி தேதி {grace_ta} ஆகும். "
                        f"நாளை அல்லது {grace_ta} தேதிக்குள் கட்ட முடியுமா?"
                    )
                else:
                    reply = (
                        f"No problem {self.name} ji. To avoid a ₹500 bounce fee, the last penalty-free date is {grace_en}. "
                        f"Can you pay by tomorrow or {grace_en}?"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="follow_up_required")
                return reply

        # 9. LLM fallback
        llm_reply = self._query_orange_llm(raw_text)
        if llm_reply:
            clean_llm = llm_reply.replace("[CALL_END]", "").strip()
            # If the LLM is concluding / sending the link (does not end with a question), ensure a closing greeting & [CALL_END]
            if "[CALL_END]" in llm_reply or not clean_llm.endswith("?"):
                self.state = "closed"
                if self.current_language == "ta":
                    if "நன்றி" not in clean_llm:
                        clean_llm = f"{clean_llm} ஆரஞ்சு ரீடெய்ல் பைனான்ஸுடன் பேசியதற்கு நன்றி, நல்ல நாளாக அமையட்டும்!"
                else:
                    if not any(g in clean_llm.lower() for g in ["have a good day", "have a great day", "have a wonderful day"]):
                        clean_llm = f"{clean_llm} Thank you for speaking with Orange Retail Finance, have a wonderful day!"
                llm_reply = f"{clean_llm} [CALL_END]"
            self.messages.append({"role": "assistant", "content": llm_reply})
            self._save_db(status="promised_to_pay" if self.state == "closed" else "follow_up_required")
            return llm_reply

        # Fallback closure
        self.state = "closed"
        if self.current_language == "ta":
            reply = f"சரி {self.name}, பேமெண்ட் லிங்க் வாட்ஸ்அப்பில் அனுப்பப்பட்டுள்ளது. நன்றி, நல்ல நாளாக அமையட்டும்! [CALL_END]"
        else:
            reply = f"Alright {self.name} ji, the payment link is shared on your WhatsApp. Have a great day! [CALL_END]"
        self.messages.append({"role": "assistant", "content": reply})
        self._save_db(status="promised_to_pay")
        return reply

    # -----------------------------------------------------
    # HOT CALL HANDLER (Firm Recovery & Overdue Escalation)
    # -----------------------------------------------------
    def _process_hot_call(self, raw_text: str, cleaned_text: str, lower_text: str) -> str:
        grace_en, grace_ta = get_grace_deadline_en_ta(days_ahead=2)
        half_amt = max(1000, (self.emi_amount // 200) * 100)

        # 1. Explicit refusal
        if is_refusal(cleaned_text):
            self.state = "closed"
            if self.current_language == "ta":
                reply = (
                    f"{self.name}, பணம் கட்டத் தவறினால் உடனடியாக சட்டப்பூர்வ நோட்டீஸ் மற்றும் நேரில் ரிகவரி நடவடிக்கை எடுக்கப்படும். "
                    f"நடவடிக்கையைத் தடுக்க வாட்ஸ்அப் லிங்க் மூலம் உடனே கட்டுங்கள். இது ஆரஞ்சு ரீடெய்ல் பைனான்ஸ் ரிகவரியின் இறுதி எச்சரிக்கை. நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"{self.name}, non-payment triggers immediate legal notice and a field recovery visit. "
                    f"Clear the UPI link on your WhatsApp to stop legal action. This is your final warning from Orange Retail Finance Recovery. Goodbye! [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="refused")
            return reply

        # 2. Already paid / Loan finished or closed
        if self.state == "already_paid_verification" or is_already_paid(cleaned_text):
            if self.state == "already_paid_verification":
                self.state = "closed"
                self.payment_commitment_date = "Loan Closure / Payment Verification"
                if self.current_language == "ta":
                    reply = (
                        f"புரிந்தது {self.name}. உங்கள் கணக்கில் லோன் க்ளோஷர் வெரிஃபிகேஷன் பதிவு செய்யப்பட்டு, 24 மணி நேரத்திற்கு ரிகவரி நிறுத்தி வைக்கப்பட்டுள்ளது. "
                        f"தயவுசெய்து பேமெண்ட் ரசீது அல்லது என்.ஓ.சி-யை வாட்ஸ்அப்பில் உடனே அனுப்புங்கள். நன்றி! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Understood, {self.name}. I have logged a loan closure verification request on your account and placed field recovery on hold for 24 hours. "
                        f"Please share your payment receipt or NOC on our WhatsApp immediately. Goodbye! [CALL_END]"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="disputed", payment_commitment_date=self.payment_commitment_date)
                return reply

            self.state = "already_paid_verification"
            if self.current_language == "ta":
                reply = (
                    f"{self.name}, எங்கள் சிஸ்டத்தில் இன்னும் ₹{self.emi_amount:,} நிலுவையில் காட்டுகிறது. "
                    f"நீங்கள் லோனை முழுவதும் முடித்திருந்தால், ரிகவரி அழைப்புகளை நிறுத்த பேமெண்ட் ரசீது அல்லது என்.ஓ.சி-யை இன்று வாட்ஸ்அப்பில் அனுப்புகிறீர்களா?"
                )
            else:
                reply = (
                    f"{self.name}, our system still shows ₹{self.emi_amount:,} overdue on your loan account. "
                    f"If your loan was already finished or paid in full, share your payment receipt or NOC on our WhatsApp support to stop recovery calls. Will you send the proof today?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="disputed")
            return reply

        # 3. Dispute check
        if self.state == "dispute_investigation" or is_loan_or_vehicle_dispute(cleaned_text):
            if self.state == "dispute_investigation" or any(w in cleaned_text or w in lower_text for w in ["அனுப்புறேன்", "சரி", "ok", "yes"]):
                self.state = "closed"
                self.payment_commitment_date = f"Dispute Ticket DISP-{self.loan_id}"
                if self.current_language == "ta":
                    reply = (
                        f"புகார் பதிவு செய்யப்பட்டுள்ளது. வாட்ஸ்அப்பில் எழுத்துப்பூர்வமாக புகார் அனுப்புங்கள். நன்றி! [CALL_END]"
                    )
                else:
                    reply = (
                        f"Dispute ticket logged for this loan. Send a written complaint on WhatsApp so recovery can be held. Goodbye! [CALL_END]"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="disputed", payment_commitment_date=self.payment_commitment_date)
                return reply

            self.state = "dispute_investigation"
            if self.current_language == "ta":
                reply = (
                    f"{self.name}, உங்கள் பெயரில் இந்த லோன் ஆக்டிவாக உள்ளது. "
                    f"இதில் புகார் இருந்தால் நான் டிக்கெட் பதிவு செய்யட்டுமா, அல்லது இ.எம்.ஐ-யை கிளியர் செய்கிறீர்களா?"
                )
            else:
                reply = (
                    f"{self.name}, our records show an active loan in your name. "
                    f"If you dispute this, shall I log an investigation ticket or will you clear it?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="disputed")
            return reply

        # Check if customer specified an excessive delay timeframe in this turn
        is_exc, exc_type = is_excessive_delay_request(cleaned_text, call_type="hot")
        parsed_delay_en, parsed_delay_ta = extract_delay_phrase(cleaned_text)
        if parsed_delay_en != "an extension":
            self.last_requested_delay_en = parsed_delay_en
            self.last_requested_delay_ta = parsed_delay_ta

        # 4. Customer clarifies or debates requested timeframe (e.g. "I told you 11 days, why are you taking me 10 days?")
        if is_delay_clarification_or_argument(cleaned_text):
            all_numbers = re.findall(r"\b\d+\b", cleaned_text)
            unique_nums = list(dict.fromkeys(all_numbers))
            if len(unique_nums) >= 2:
                nums_sorted = sorted([int(n) for n in unique_nums[:2]])
                timeframe_en = f"Whether {nums_sorted[0]} days or {nums_sorted[1]} days"
                timeframe_ta = f"{nums_sorted[0]} நாட்களானாலும் {nums_sorted[1]} நாட்களானாலும்"
            elif unique_nums:
                num = unique_nums[0]
                timeframe_en = f"Even for {num} days"
                timeframe_ta = f"{num} நாட்களுக்கும்"
            else:
                timeframe_en = "Any extension beyond 48 hours"
                timeframe_ta = "கூடுதல் அவகாசம்"

            self.state = "hot_final_warning"
            if self.current_language == "ta":
                reply = (
                    f"{timeframe_ta} {self.name}, அவ்வளவு நாட்கள் காத்திருக்க முடியாது. "
                    f"இன்று குறைந்தது ₹{half_amt:,} கட்டவில்லை என்றால் நாளை ரிகவரி டீம் உங்கள் வீட்டிற்கு வரும். "
                    f"நாளை காலைக்குள் கட்ட முடியுமா?"
                )
            else:
                reply = (
                    f"{timeframe_en}, {self.name}, waiting that long is strictly not permitted. "
                    f"If at least ₹{half_amt:,} is not paid today, our recovery team will visit your home tomorrow. "
                    f"Can you pay this by tomorrow morning?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="escalated")
            return reply

        # 5. Customer asks about consequences of non-payment (e.g. "what will happen if I don't pay?")
        if is_consequences_inquiry(cleaned_text):
            self.state = "hot_token_demanded"
            if self.current_language == "ta":
                reply = (
                    f"கட்டவில்லை என்றால் ₹500 பவுன்ஸ் சார்ஜ், 36% அபராத வட்டி, சிபில் டிஃபால்ட் ரிப்போர்ட்டிங் மற்றும் நேரில் ரிகவரி நடவடிக்கை எடுக்கப்படும். "
                    f"இதைத் தவிர்க்க இன்று ₹{half_amt:,} ஆவது கட்ட முடியுமா?"
                )
            else:
                reply = (
                    f"If not cleared, ₹500 bounce fees, 36% penal interest, CIBIL default reporting, and a field recovery visit will proceed. "
                    f"Can you arrange at least ₹{half_amt:,} today to avoid this?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="escalated")
            return reply

        # 6. Customer commits to an acceptable short date in Hot Call (e.g. "this evening", "tomorrow morning", "tomorrow")
        # Only triggers if the timeframe is in a positive (non-negated) clause and NOT an excessive (2+ days) extension
        is_delay, promised_date = is_delay_promise(cleaned_text, language=self.current_language, call_type="hot")
        if is_delay and not is_exc:
            self.state = "closed"
            self.payment_commitment_date = promised_date
            if self.current_language == "ta":
                reply = (
                    f"சரி {self.name}, {promised_date} சிஸ்டத்தில் பதிவு செய்யப்பட்டது. "
                    f"பேமெண்ட் லிங்க் வாட்ஸ்அப்பில் அனுப்பப்பட்டுள்ளது, நேரில் ரிகவரியைத் தவிர்க்க குறித்த நேரத்தில் கட்டுங்கள். நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"Noted for {promised_date}, {self.name}. Urgent payment link is sent to your WhatsApp—ensure it is cleared on time to avoid field recovery. "
                    f"Goodbye! [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="promised_to_pay", payment_commitment_date=promised_date)
            return reply

        # 7. Customer asks for excessive delay (2+ days / 1 week / 10 days / salary / next month) OR says no money / unable today or tomorrow
        is_no_money = is_unable_today_or_negative(cleaned_text) or any(w in lower_text for w in [
            "no money", "don't have money", "dont have money", "don t have money", "money right now", "paisa illa", "panam illa", "kaasu illa", "kasu illa", "kashtam", "paise nahi", "paise nahi hai"
        ])

        if is_exc or is_no_money:
            if self.state not in ("hot_token_demanded", "hot_final_warning"):
                self.state = "hot_token_demanded"
                if self.last_requested_delay_en and parsed_delay_en != "an extension":
                    if self.current_language == "ta":
                        reply = (
                            f"{self.name}, {self.last_requested_delay_ta} காத்திருக்க முடியாது, இ.எம்.ஐ {self.overdue_days} நாட்களாக நிலுவையில் உள்ளது. "
                            f"நேரில் ரிகவரியைத் தடுக்க குறைந்தது ₹{half_amt:,} ஆவது இன்று கட்டுங்கள். லிங்க் அனுப்பட்டுமா?"
                        )
                    else:
                        reply = (
                            f"Waiting {self.last_requested_delay_en} is strictly not possible, {self.name}; your EMI is already {self.overdue_days} days overdue. "
                            f"Pay at least ₹{half_amt:,} right now via UPI link to hold field recovery. Shall I send the link?"
                        )
                else:
                    if self.current_language == "ta":
                        reply = (
                            f"{self.name}, கூடுதல் அவகாசம் தர முடியாது, இ.எம்.ஐ {self.overdue_days} நாட்களாக நிலுவையில் உள்ளது. "
                            f"நேரில் ரிகவரியைத் தடுக்க குறைந்தது ₹{half_amt:,} ஆவது இன்று கட்டுங்கள். லிங்க் அனுப்பட்டுமா?"
                        )
                    else:
                        reply = (
                            f"An extension is strictly not possible, {self.name}; your EMI is already {self.overdue_days} days overdue. "
                            f"Pay at least ₹{half_amt:,} right now via UPI link to hold field recovery. Shall I send the link?"
                        )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="escalated")
                return reply
            elif self.state == "hot_token_demanded":
                self.state = "hot_final_warning"
                delay_phrase_en = f"waiting {self.last_requested_delay_en}" if self.last_requested_delay_en else "any further extension"
                delay_ta = self.last_requested_delay_ta or "கூடுதல் அவகாசம்"
                if self.current_language == "ta":
                    reply = (
                        f"{self.name}, {delay_ta} காத்திருக்க முடியாது. இன்று ₹{half_amt:,} கட்டவில்லை என்றால் நாளை காலை ரிகவரி டீம் உங்கள் வீட்டிற்கு வரும். "
                        f"நாளை காலைக்குள் கட்ட முடியுமா?"
                    )
                else:
                    reply = (
                        f"{self.name}, {delay_phrase_en} is strictly not possible. If at least ₹{half_amt:,} is not paid today, our recovery team will visit your home tomorrow. "
                        f"Can you pay this by tomorrow morning?"
                    )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="escalated")
                return reply
            else:
                self.state = "closed"
                if self.last_requested_delay_en:
                    self.payment_commitment_date = f"{self.last_requested_delay_en} (Escalated)"
                    if self.current_language == "ta":
                        reply = (
                            f"{self.name}, நீங்கள் கூறிய {self.last_requested_delay_ta} குறித்துக்கொள்ளப்பட்டது, ஆனால் இன்று பணம் கட்டாததால் உங்கள் கணக்கு உடனடி சட்ட நடவடிக்கைக்கும் நேரில் ரிகவரிக்கும் மாற்றப்படுகிறது. "
                            f"நடவடிக்கையைத் தடுக்க வாட்ஸ்அப் லிங்க் மூலம் உடனே கட்டுங்கள். இது ஆரஞ்சு ரீடெய்ல் பைனான்ஸ் ரிகவரியின் இறுதி எச்சரிக்கை. நன்றி! [CALL_END]"
                        )
                    else:
                        reply = (
                            f"We have noted your statement for {self.last_requested_delay_en}, {self.name}, but since no payment is made today, your account is now escalated for immediate legal notice and a field recovery visit. "
                            f"Clear the WhatsApp UPI link immediately to stop legal action. This is your final warning from Orange Retail Finance Recovery. Goodbye! [CALL_END]"
                        )
                else:
                    if self.current_language == "ta":
                        reply = (
                            f"{self.name}, இன்று பணம் கட்டாததால் உங்கள் கணக்கு நேரில் ரிகவரி மற்றும் சட்ட நடவடிக்கைக்கு மாற்றப்படுகிறது. "
                            f"நடவடிக்கையைத் தடுக்க வாட்ஸ்அப் லிங்க் மூலம் உடனே கட்டுங்கள். இது ஆரஞ்சு ரீடெய்ல் பைனான்ஸ் ரிகவரியின் இறுதி எச்சரிக்கை. நன்றி! [CALL_END]"
                        )
                    else:
                        reply = (
                            f"Since no payment is made today, {self.name}, your account is now escalated for immediate legal notice and a field recovery visit. "
                            f"Clear the WhatsApp UPI link immediately to stop legal action. This is your final warning from Orange Retail Finance Recovery. Goodbye! [CALL_END]"
                        )
                self.messages.append({"role": "assistant", "content": reply})
                self._save_db(status="escalated")
                return reply

        # 8. Immediate positive payment agreement
        if not is_refusal(cleaned_text) and is_positive_response(cleaned_text):
            self.state = "closed"
            self.payment_commitment_date = "Immediate"
            self.payment_mode_preference = "Urgent UPI Link"
            if self.current_language == "ta":
                reply = (
                    f"சரி {self.name}, அவசர பேமெண்ட் லிங்க் உங்கள் வாட்ஸ்அப்பிற்கு அனுப்பப்பட்டுள்ளது. "
                    f"ரிகவரியைத் தவிர்க்க 1 மணி நேரத்திற்குள் கட்டுங்கள். நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"Understood, {self.name}. The urgent payment link is dispatched to your WhatsApp right now—clear it within 1 hour to hold field recovery. "
                    f"Goodbye! [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="promised_to_pay", payment_commitment_date="Immediate", payment_mode_preference="Urgent UPI Link")
            return reply

        # 9. Customer offers partial payment
        partial_match = re.search(r"\b(\d{3,5})\b", cleaned_text)
        has_partial_words = any(w in cleaned_text or w in lower_text for w in [
            "ஆயிரம்", "இரண்டாயிரம்", "பாதி", "கொஞ்சம்", "மட்டும்", "hazar", "thousand", "half", "partial", "sirf"
        ])
        if (partial_match or has_partial_words) and any(w in cleaned_text or w in lower_text for w in ["இருக்கு", "தருகிறேன்", "கட்டுகிறேன்", "கட்டுறேன்", "உள்ளது", "can pay", "can i pay", "will pay", "only have", "mere paas"]):
            self.state = "closed"
            partial_str = f"₹{partial_match.group(1)}" if partial_match else f"₹{half_amt:,}"
            if self.current_language == "ta":
                reply = (
                    f"சரி {self.name}, ரிகவரியைத் தடுக்க {partial_str} இப்போது யு.பி.ஐ மூலம் கட்டுங்கள், மீதித் தொகையை 48 மணி நேரத்திற்குள் கிளியர் செய்யுங்கள். "
                    f"லிங்க் வாட்ஸ்அப்பில் அனுப்பப்பட்டுள்ளது. நன்றி! [CALL_END]"
                )
            else:
                reply = (
                    f"Alright {self.name}, pay {partial_str} right now via the WhatsApp UPI link to hold recovery, "
                    f"and clear the balance strictly within 48 hours. Goodbye! [CALL_END]"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="promised_to_pay", payment_commitment_date=f"Partial {partial_str} Today")
            return reply

        # 10. First turn confrontation (state == "greeting")
        if self.state == "greeting":
            self.state = "hot_consequence_demand"
            if self.current_language == "ta":
                reply = (
                    f"கவனியுங்கள் {self.name}, உங்கள் ₹{self.emi_amount:,} லோன் இ.எம்.ஐ {self.overdue_days} நாட்களாக நிலுவையில் உள்ளது. "
                    f"இப்போதே யு.பி.ஐ மூலம் கட்டுகிறீர்களா அல்லது இன்று மாலையா?"
                )
            else:
                reply = (
                    f"Listen {self.name}, your loan EMI of ₹{self.emi_amount:,} is overdue by {self.overdue_days} days. "
                    f"Will you clear it right now via UPI link, or by this evening?"
                )
            self.messages.append({"role": "assistant", "content": reply})
            self._save_db(status="escalated")
            return reply

        # 11. LLM fallback
        llm_reply = self._query_orange_llm(raw_text)
        if llm_reply:
            clean_llm = llm_reply.replace("[CALL_END]", "").strip()
            if "[CALL_END]" in llm_reply or not clean_llm.endswith("?"):
                self.state = "closed"
                if self.current_language == "ta":
                    if "எச்சரிக்கை" not in clean_llm and "நன்றி" not in clean_llm:
                        clean_llm = f"{clean_llm} இது ஆரஞ்சு ரீடெய்ல் பைனான்ஸ் ரிகவரியின் இறுதி எச்சரிக்கை. நன்றி!"
                else:
                    if not any(g in clean_llm.lower() for g in ["goodbye", "good day", "final warning"]):
                        clean_llm = f"{clean_llm} This is your final warning from Orange Retail Finance Recovery. Goodbye!"
                llm_reply = f"{clean_llm} [CALL_END]"
            self.messages.append({"role": "assistant", "content": llm_reply})
            self._save_db(status="escalated")
            return llm_reply

        # Final closure fallback
        self.state = "closed"
        if self.current_language == "ta":
            reply = (
                f"{self.name}, உங்கள் அழைப்பு பதிவு செய்யப்பட்டது. பேமெண்ட் லிங்க் வாட்ஸ்அப்பில் உள்ளது, உடனே கட்டுங்கள். "
                f"இது ஆரஞ்சு ரீடெய்ல் பைனான்ஸ் ரிகவரியின் இறுதி எச்சரிக்கை. நன்றி! [CALL_END]"
            )
        else:
            reply = (
                f"Your call is logged, {self.name}. The payment link is on your WhatsApp—clear it immediately to avoid field recovery. "
                f"This is your final warning from Orange Retail Finance Recovery. Goodbye! [CALL_END]"
            )
        self.messages.append({"role": "assistant", "content": reply})
        self._save_db(status="escalated")
        return reply

    # -----------------------------------------------------
    # DEEPSEEK LLM FALLBACK FOR NATURAL NBFC CONVERSATION
    # -----------------------------------------------------
    def _query_orange_llm(self, customer_text: str) -> str | None:
        if not DEEPSEEK_API_KEY:
            return None
        try:
            today_en, today_ta = get_today_str_en_ta()
            grace_en, grace_ta = get_grace_deadline_en_ta(days_ahead=2)
            lang_instruction = (
                "Respond ONLY in natural, polite conversational Tamil (Tamil script). NEVER use Hindi, Malayalam, or Punjabi. Always finish your last sentence with a full stop (.) or question mark (?)."
                if self.current_language == "ta" else
                "Respond ONLY in clear, professional Indian English. NEVER use Tamil, Malayalam, Telugu, Hindi, or Punjabi. Always finish your last sentence with a period (.) or question mark (?)."
            )
            tone_instruction = (
                f"You are Priya, a polite, empathetic, and persuasive female collections specialist at Orange Retail Finance. "
                f"IMPORTANT: Today's date is {today_en} ({today_ta}). The borrower's EMI is due today ({today_en}), and the maximum penalty-free grace period deadline is {grace_en} ({grace_ta}, 48 hours from today). "
                "Your goal is to politely explain that paying within the grace period avoids a ₹500 bounce charge and protects their CIBIL score (750+), secure a specific Promise-to-Pay (PTP) date/time, and offer to send a WhatsApp UPI link. "
                "Do NOT end the call prematurely if the customer says they cannot pay today—ask them WHEN they can pay."
                if self.call_type == "soft" else
                f"You are Kabir, a firm, authoritative senior recovery officer at Orange Retail Finance. Today's date is {today_en} and final deadline is {grace_en} ({grace_ta}). "
                f"Address the borrower strictly by their name ({self.name}) without 'ji', 'Sir', or 'Ma'am'. "
                "Your goal is to firmly warn the borrower about ₹500 bounce charges, 36% penal interest, CIBIL default reporting, and field recovery visits, and demand an immediate full or partial payment commitment via WhatsApp UPI link."
            )
            system_prompt = (
                f"{tone_instruction} "
                f"Borrower Name: {self.name}, Loan Type: {self.loan_type}, Loan ID: {self.loan_id}, EMI Amount: ₹{self.emi_amount:,}, Due Date: {self.due_date}, Final Grace Date: {grace_en}, Overdue Days: {self.overdue_days}. "
                "CRITICAL: In your response, do NOT repeat the full loan type name (such as Micro Loan Against Property or Two Wheeler Loan) or loan ID; refer to it simply as 'லோன்' (or 'loan'). "
                "Keep your response concise and complete: 2 short sentences (under 40 words total), suitable for a live phone call. Never leave a sentence incomplete. "
                "Only append [CALL_END] at the very end if the customer has already confirmed a final payment link dispatch or the conversation is completely finished. "
                f"{lang_instruction}"
            )
            recent_msgs = [{"role": "system", "content": system_prompt}] + self.messages[-6:]
            resp = requests.post(
                f"{DEEPSEEK_BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "deepseek-chat",
                    "messages": recent_msgs,
                    "max_tokens": 220,
                    "temperature": 0.2
                },
                timeout=3.2
            )
            if resp.ok:
                content = resp.json()["choices"][0]["message"]["content"].strip()
                content = re.sub(r"[\u0A00-\u0A7F]+", "", content).strip()
                content = re.sub(r"[\*\#]", "", content).strip()
                # Ensure sentence is never cut off mid-word if token limit was reached
                if content and not content.endswith((".", "?", "!", "]")):
                    last_punct = max(content.rfind("."), content.rfind("?"), content.rfind("!"))
                    if last_punct > 20:
                        content = content[: last_punct + 1].strip()
                    else:
                        content = content + "."
                return content
        except Exception as e:
            print(f"[ORANGE LLM FALLBACK WARNING] {e}")
        return None


# =========================================================
# ACTIVE VOICE AGENT ALIAS (CURRENT DEMO: ORANGE RETAIL FINANCE)
# =========================================================
VoiceAgent = OrangeFinanceAgent


# =========================================================
# HEALTHMUG AGENT (PRESERVED & COMMENTED OUT FOR NEXT HEALTHMUG DEMO)
# To re-activate HealthMug demo in future, uncomment block below:
# =========================================================
# # =========================================================
# # HEALTHMUG MOCK ORDER & INVENTORY DATABASE
# # =========================================================
#
# HEALTHMUG_ORDERS = {
#     "HM78453": {
#         "order_id": "HM78453",
#         "owner": "vijay",
#         "status": "shipped",
#         "product": "Dr. Reckeweg R89 Hair Care Drops & Arnica Montana",
#         "expected_delivery_en": "6 November",
#         "expected_delivery_hi": "6 नवंबर",
#         "tracking_en": "reached the local delivery facility",
#         "tracking_hi": "लोकल डिलीवरी सेंटर पर पहुँच चुका है",
#     },
#     "HM82719": {
#         "order_id": "HM82719",
#         "owner": "shubham mishra",
#         "status": "delivered",
#         "product": "ABC Syrup",
#         "delivery_date_en": "2 November",
#         "delivery_date_hi": "2 नवंबर",
#     },
#     "HM92831": {
#         "order_id": "HM92831",
#         "owner": "demo",
#         "status": "return_received",
#         "product": "Baidyanath Chyawanprash Special",
#         "refund_status": "initiated",
#         "refund_date_en": "2 November",
#         "refund_date_hi": "2 नवंबर",
#     },
#     "HM88210": {
#         "order_id": "HM88210",
#         "owner": "demo",
#         "status": "return_rejected",
#         "product": "SBL Liv T Tonic",
#     },
#     "HM12345": {
#         "order_id": "HM12345",
#         "owner": "demo",
#         "status": "processing",
#         "product": "Himalaya Ashwagandha Tablets",
#     },
# }
#
# HEALTHMUG_PRODUCTS = {
#     "telmisartan": {
#         "name": "Telmisartan 40 mg",
#         "pack": "a strip of 15 tablets",
#         "pack_hi": "15 टैबलेट की स्ट्रिप",
#         "price": 115,
#         "available": True,
#         "eta_en": "2 to 3 days",
#         "eta_hi": "2 से 3 दिन",
#     },
#     "abc syrup": {
#         "name": "ABC Syrup",
#         "pack": "a 200 ml bottle",
#         "pack_hi": "200 ml की बोतल",
#         "price": 185,
#         "available": True,
#         "eta_en": "2 to 3 days",
#         "eta_hi": "2 से 3 दिन",
#     },
#     "ashwagandha": {
#         "name": "Himalaya Ashwagandha",
#         "pack": "a pack of 60 tablets",
#         "pack_hi": "60 टैबलेट का पैक",
#         "price": 210,
#         "available": True,
#         "eta_en": "2 to 3 days",
#         "eta_hi": "2 से 3 दिन",
#     },
#     "r89": {
#         "name": "Dr. Reckeweg R89 Hair Care Drops",
#         "pack": "a 30 ml dropper bottle",
#         "pack_hi": "30 ml ड्रॉपर बोतल",
#         "price": 315,
#         "available": True,
#         "eta_en": "2 to 3 days",
#         "eta_hi": "2 से 3 दिन",
#     },
# }
#
#
# # =========================================================
# # HEALTHMUG NLP & INTENT HELPERS
# # =========================================================
#
# HINDI_DIGITS_MAP = str.maketrans("०१२३४५६७८९", "0123456789")
#
# SPOKEN_NUMBERS_MAP = {
#     # English spoken digits
#     "zero": "0", "oh": "0", "one": "1", "two": "2", "to": "2", "too": "2",
#     "three": "3", "four": "4", "for": "4", "five": "5", "six": "6",
#     "seven": "7", "eight": "8", "ate": "8", "nine": "9",
#     # Hindi spoken digits
#     "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4",
#     "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6", "सात": "7",
#     "आठ": "8", "नौ": "9",
#     # Devanagari-transliterated English spoken digits
#     "जीरो": "0", "ज़ीरो": "0", "वन": "1", "टू": "2", "थ्री": "3",
#     "फोर": "4", "फ़ोर": "4", "फाइव": "5", "फ़ाइव": "5", "सिक्स": "6",
#     "सेवन": "7", "सेवेन": "7", "एट": "8", "एट्ट": "8", "नाइन": "9",
# }
#
#
# def extract_order_id(text: str) -> str | None:
#     """
#     Extracts Order ID such as HM78453, HM 82719, एचएम 78453, 845722, or spoken digit sequences.
#     """
#     norm = normalize_transcript(text.translate(HINDI_DIGITS_MAP))
#     upper = norm.upper()
#
#     # Check known demo order IDs first (if digits appear directly)
#     for known_digits in ["78453", "82719", "92831", "88210", "12345"]:
#         if known_digits in upper:
#             return f"HM{known_digits}"
#
#     # Match explicit HM + digits
#     m = re.search(r"(?:HM|एचएम|एच\s*एम)[\s\-]*(\d{3,8})", upper)
#     if m:
#         return f"HM{m.group(1)}"
#
#     # Avoid matching 6-digit pincodes when customer is speaking an address
#     if any(addr_word in upper for addr_word in ["SECTOR", "NOIDA", "TOWER", "NAGAR", "ROAD", "STREET", "FLAT", "HOUSE", "COLONY", "VIEW", "DELHI", "PRADESH", "PIN", "PINCODE"]):
#         return None
#
#     # Match standalone 4 to 8 digit numbers only when order/ID context or not a 10-digit phone
#     m_digits = re.search(r"\b(\d{4,8})\b", upper)
#     if m_digits:
#         return f"HM{m_digits.group(1)}"
#
#     # Convert spoken number words to contiguous digit runs (prevents merging repeated order IDs)
#     words = norm.lower().split()
#     runs: list[str] = []
#     current_run: list[str] = []
#     repeat_mult = 1
#
#     for w in words:
#         if w in ("double", "डबल"):
#             repeat_mult = 2
#             continue
#         if w in ("triple", "ट्रिपल"):
#             repeat_mult = 3
#             continue
#
#         mapped = SPOKEN_NUMBERS_MAP.get(w)
#         if mapped is not None:
#             current_run.append(mapped * repeat_mult)
#             repeat_mult = 1
#         elif w.isdigit():
#             current_run.append(w * repeat_mult)
#             repeat_mult = 1
#         else:
#             repeat_mult = 1
#             if current_run:
#                 runs.append("".join(current_run))
#                 current_run = []
#
#     if current_run:
#         runs.append("".join(current_run))
#
#     for run in runs:
#         for known_digits in ["78453", "82719", "92831", "88210", "12345"]:
#             if known_digits in run:
#                 return f"HM{known_digits}"
#         if 4 <= len(run) <= 8:
#             return f"HM{run}"
#
#     return None
#
#
# def check_language_switch_request(text: str) -> str | None:
#     """
#     Checks if the customer explicitly requested to switch to Hindi or English.
#     Returns 'hi' or 'en' if a language switch was requested, otherwise None.
#     Default language remains English unless explicitly switched.
#     """
#     lower = normalize_transcript(text).lower()
#
#     # Any mention of Hindi ("kya ham hindi me baat kar sakte hai", "talk in hindi", etc.)
#     if any(h in lower for h in ["hindi", "jindi", "हिंदी", "हिन्दी"]):
#         return "hi"
#
#     # Any mention of English ("can we talk in english", "continue in english", "इंग्लिश में", etc.)
#     if any(e in lower for e in ["english", "inglish", "इंग्लिश", "अंग्रेजी", "अंग्रेज़ी"]):
#         return "en"
#
#     return None
#
#
# def is_affirmative(text: str) -> bool:
#     lower = text.lower()
#     if re.search(r"\b(no|not|nahi|never|dont|don't)\b", lower) or any(w in text for w in ["नहीं", "मत"]):
#         return False
#     if re.search(r"\b(yes|yeah|yep|sure|ok|okay|alright|confirm|proceed|please|haan|hanji|ji|bilkul|theek|thik|correct|right|sahi|perfect)\b", lower):
#         return True
#     pos_hi = ["हाँ", "हां", "जी", "बिल्कुल", "ठीक है", "ओके", "कर दीजिए", "कर दो", "यस", "प्लीज", "प्लीज़", "सही है", "सही"]
#     return any(w in text for w in pos_hi)
#
#
# def is_negative_or_done(text: str) -> bool:
#     lower = text.lower()
#     # Never treat as done if the customer is asking about another order, searching, or asking a new question
#     if any(w in lower for w in [
#         "another", "other", "order", "question", "help", "check", "want", "have", "one more",
#         "can you", "could you", "search", "website", "tell", "suggest", "recommend", "buy",
#         "purchase", "looking", "available", "schedule", "call", "एक और", "दूसरा", "बता", "सर्च"
#     ]):
#         return False
#     explicit_done = [
#         "that's all", "thats all", "no thank", "nothing else", "aur kuch nahi",
#         "और कुछ नहीं", "बस इतना ही"
#     ]
#     if any(w in lower or w in text for w in explicit_done):
#         return True
#     # Only treat short responses as closing
#     if len(lower.split()) > 5:
#         return False
#     if re.search(r"\b(no|nothing|nope|nahi|bas|bye|goodbye)\b", lower):
#         return True
#     done_phrases = [
#         "नहीं", "नो", "बस", "धन्यवाद", "thank you", "thanks"
#     ]
#     return any(w in lower or w in text for w in done_phrases)
#
#
# # =========================================================
# # LIVE HEALTHMUG WEBSITE CATALOG SEARCH & ADDRESS HELPERS
# # =========================================================
#
# NON_PHARMACY_BLOCKLIST = {
#     "cycle", "bicycle", "bike", "motorbike", "motorcycle", "car", "scooter", "scooty",
#     "truck", "bus", "train", "flight", "airplane", "helicopter", "laptop", "computer",
#     "mobile", "phone", "iphone", "smartphone", "television", "tv", "fridge", "refrigerator",
#     "washing machine", "air conditioner", "ac", "cooler", "fan", "microwave", "oven",
#     "camera", "watch", "smartwatch", "headphones", "earphones", "speaker", "printer",
#     "keyboard", "mouse", "monitor", "router", "shoes", "sneakers", "sandals", "slippers",
#     "shirt", "tshirt", "t-shirt", "jeans", "trousers", "pants", "jacket", "coat", "dress",
#     "saree", "kurti", "suit", "lehenga", "skirt", "shorts", "socks", "underwear",
#     "furniture", "sofa", "bed", "mattress", "table", "chair", "almirah", "wardrobe",
#     "cupboard", "curtain", "carpet", "cement", "bricks", "paint", "tiles", "tyre", "tire",
#     "helmet", "cricket", "football", "bat", "ball", "racket", "badminton", "tennis",
#     "guitar", "piano", "drum", "book", "notebook", "pen", "pencil", "bag", "backpack",
#     "suitcase", "luggage", "pizza", "burger", "pasta", "biryani", "noodles", "cake",
#     "pastry", "ice cream", "cold drink", "soda", "beer", "wine", "whiskey", "vodka",
#     "alcohol", "cigarette", "tobacco", "pan masala", "gutkha", "gold", "silver",
#     "diamond", "ring", "necklace", "earring", "bracelet", "bangle", "real estate",
#     "flat", "apartment", "plot", "land",
#     "साइकिल", "बाइसिकल", "बाइक", "कार", "स्कूटर", "लैपटॉप", "मोबाइल", "टीवी", "फ्रिज", "जूते", "शर्ट", "जींस", "फुटबॉल", "बैट"
# }
#
# GENERIC_MODIFIERS = {
#     "ayurvedic", "ayurveda", "homeopathic", "homeopathy", "unani", "herbal", "organic",
#     "natural", "medicine", "medicines", "product", "products", "item", "items",
#     "supplement", "supplements", "tablet", "tablets", "capsule", "capsules", "syrup",
#     "drops", "oil", "cream", "gel", "powder", "ointment", "tonic", "lotion",
#     "good", "best", "some", "any", "new", "original", "pure", "healthmug",
#     "आयुर्वेदिक", "आयुर्वेद", "होम्योपैथिक", "दवा", "दवाई", "प्रोडक्ट"
# }
#
# # Common STT phonetic misrecognitions for Indian pharmacy / Ayurveda / Homeopathy products
# STT_PRODUCT_CORRECTIONS = {
#     "leukol": "Lukol",
#     "lucol": "Lukol",
#     "lukewarm": "Lukol",
#     "leukon": "Lukol",
#     "lucal": "Lukol",
#     "lukoil": "Lukol",
#     "liv52": "Liv 52",
#     "live 52": "Liv 52",
#     "leaf 52": "Liv 52",
#     "liv fifty two": "Liv 52",
#     "spearman": "Speman",
#     "spemen": "Speman",
#     "sistone": "Cystone",
#     "septaline": "Septilin",
#     "ashvagandha": "Ashwagandha",
#     "ashwaganda": "Ashwagandha",
#     "shilajeet": "Shilajit",
#     "chawanprash": "Chyawanprash",
#     "chyavanprash": "Chyawanprash",
#     "trifla": "Triphala",
#     "trifala": "Triphala",
#     "brami": "Brahmi",
#     "gokshur": "Gokshura",
#     "bringraj": "Bhringraj",
#     "aloevera": "Aloe Vera",
# }
#
# # Conversational filler / framing words that should NEVER be part of an extracted product name
# CONVERSATIONAL_STOP_WORDS = {
#     "i", "me", "my", "we", "us", "our", "you", "your", "yours", "he", "she", "it", "they", "them",
#     "am", "is", "are", "was", "were", "be", "been", "being",
#     "do", "does", "did", "doing", "have", "has", "had", "having",
#     "can", "could", "will", "would", "shall", "should", "may", "might", "must",
#     "want", "wanted", "wants", "need", "needed", "needs", "like", "liked",
#     "buy", "buying", "purchase", "purchasing", "order", "ordering", "get", "getting", "take", "taking",
#     "check", "checking", "checked", "search", "searching", "searched", "look", "looking", "see", "seeing",
#     "find", "finding", "know", "knowing", "ask", "asking", "tell", "telling", "confirm", "confirming",
#     "available", "availability", "stock", "instock", "there", "here", "where", "when", "what", "which", "who", "how",
#     "that", "this", "these", "those", "some", "any", "one", "ones", "thing", "things", "something", "anything",
#     "a", "an", "the", "to", "for", "of", "in", "on", "at", "by", "with", "from", "about", "into", "onto",
#     "and", "or", "not", "no", "yes", "yeah", "yep", "nope", "but", "so", "if", "whether", "because", "as",
#     "just", "only", "also", "too", "very", "really", "actually", "basically", "literally", "simply",
#     "once", "again", "right", "now", "today", "currently", "still", "already", "yet",
#     "please", "pls", "plz", "kindly", "sir", "mam", "maam", "ma'am", "madam", "guys", "team", "agent",
#     "hello", "hi", "hey", "ok", "okay", "alright", "well", "um", "uh", "hmm", "ah", "oh",
#     "website", "site", "web", "app", "online", "store", "shop", "page", "list", "catalog",
#     "healthmug", "helpmug", "health", "mug", "com", "www", "http", "https",
#     "sell", "selling", "keep", "keeping", "provide", "providing", "deliver", "delivering",
#     "price", "prices", "prize", "rate", "rates", "cost", "costs", "mrp", "range", "budget",
#     "under", "below", "above", "between", "around", "rupees", "rupee", "rs", "inr", "much",
# }
#
# GENERAL_CATEGORY_WORDS = {
#     "multivitamin", "multivitamins", "vitamin", "vitamins", "protein", "proteins",
#     "creatine", "shampoo", "soap", "facewash", "toothpaste", "oil", "calcium", "iron",
#     "omega", "probiotic", "probiotics", "collagen", "biotin", "gainer", "whey", "honey",
#     "sanitizer", "lotion", "sunscreen", "serum", "chyawanprash", "shilajit", "ashwagandha",
#     "triphala", "giloy", "neem", "tulsi", "amla", "condom", "condoms", "diaper", "diapers"
# }
#
#
# def apply_stt_product_corrections(text: str) -> str:
#     """
#     Fixes common STT misrecognitions of medicine names (e.g., 'Leukol' / 'lukewarm' -> 'Lukol').
#     """
#     out = text
#     for wrong, right in STT_PRODUCT_CORRECTIONS.items():
#         out = re.sub(rf"\b{re.escape(wrong)}\b", right, out, flags=re.I)
#     return out
#
#
# def generate_phonetic_variants(word: str) -> list[str]:
#     """
#     Generates phonetic spelling variants for Indian medicine names transcribed by English STT
#     (e.g., 'leukol' -> 'lukol', 'lucol'; 'calmegh' -> 'kalmegh').
#     """
#     w = word.lower().strip()
#     if len(w) < 4:
#         return [w]
#     variants = []
#     replacements = [
#         ("leu", "lu"), ("lu", "leu"),
#         ("k", "c"), ("c", "k"),
#         ("ph", "f"), ("f", "ph"),
#         ("v", "w"), ("w", "v"),
#         ("ee", "i"), ("oo", "u"),
#         ("z", "s"), ("s", "z"),
#         ("sh", "s"),
#     ]
#     for old, new in replacements:
#         if old in w:
#             v = w.replace(old, new, 1)
#             if v != w and v not in variants:
#                 variants.append(v)
#     # Combined leu->lu + c->k
#     if "leu" in w:
#         v2 = w.replace("leu", "lu", 1).replace("c", "k")
#         if v2 not in variants and v2 != w:
#             variants.append(v2)
#     return variants
#
#
# def extract_product_query(text: str) -> str:
#     """
#     Smartly extracts ONLY the product name from any conversational customer sentence.
#     Examples:
#       - "Can I have an Ayurvedic protein?" -> "Ayurvedic protein"
#       - "I want to buy a Leukol tablet, do you have that?" -> "Lukol tablet"
#       - "I am checking helpmug.com website but there are there is Himalaya lukewarm tablet available. Can you check once again?" -> "Himalaya Lukol tablet"
#     """
#     # 1. Apply phonetic STT medicine corrections first
#     corrected = apply_stt_product_corrections(text)
#
#     # 2. Remove URLs/domains like healthmug.com / helpmug.com
#     cleaned = re.sub(r"\b(?:https?://)?(?:www\.)?(?:healthmug|helpmug)\.(?:com|in)\b", " ", corrected, flags=re.I)
#
#     # 3. Extract meaningful product tokens (preserving original casing) while filtering conversational framing words
#     raw_tokens = re.findall(r"[A-Za-z0-9\u0900-\u097F]+(?:\-[A-Za-z0-9\u0900-\u097F]+)*", cleaned)
#     product_tokens = []
#     hindi_stop = {
#         "क्या", "आपके", "पास", "हेल्थमग", "पर", "यहाँ", "उपलब्ध", "है", "हैं", "मिलेगा", "मिलेगी",
#         "अवेलेबल", "मुझे", "चाहिए", "खरीदना", "लेना", "बुक", "करना", "एक", "कोई", "जरा", "चेक", "बताइए"
#     }
#     for tok in raw_tokens:
#         low_tok = tok.lower()
#         if low_tok in CONVERSATIONAL_STOP_WORDS or tok in hindi_stop:
#             continue
#         product_tokens.append(tok)
#
#     if product_tokens:
#         return " ".join(product_tokens)
#
#     # Fallback if all tokens were filtered
#     return text.strip(" ,.?!।")
#
#
# _CATALOG_SEARCH_CACHE: dict[str, tuple[bool, str, list[dict], bool]] = {}
#
#
# def _query_healthmug_predictions_api(term: str, include_full_list: bool = False) -> list[dict]:
#     """
#     Calls HealthMug getsearchpredictions API and getproductlist API, returning
#     candidate product dicts: [{"name": str, "price": int | None, "mrp": int | None}].
#     """
#     candidates: list[dict] = []
#     seen_names: set[str] = set()
#
#     try:
#         resp = requests.post(
#             "https://api.healthmug.com/productlist/getsearchpredictions",
#             json={"search": term},
#             headers={
#                 "X-Requested-With": "XMLHttpRequest",
#                 "Content-Type": "application/json",
#                 "User-Agent": "Mozilla/5.0",
#                 "Origin": "https://www.healthmug.com",
#                 "Referer": "https://www.healthmug.com/",
#             },
#             timeout=2.5,
#         )
#         if resp.ok:
#             data = resp.json()
#             for pr in (data.get("products") or []):
#                 name = (pr.get("name") or "").strip()
#                 if name and name.lower() not in seen_names:
#                     seen_names.add(name.lower())
#                     price = pr.get("price") or pr.get("mrp")
#                     mrp = pr.get("mrp") or price
#                     candidates.append({
#                         "name": name,
#                         "price": int(price) if price is not None else None,
#                         "mrp": int(mrp) if mrp is not None else None,
#                     })
#     except Exception as e:
#         print(f"[HEALTHMUG SEARCH WARNING] {e}")
#
#     if not candidates or include_full_list:
#         try:
#             resp2 = requests.post(
#                 "https://api.healthmug.com/productlist/getproductlist",
#                 json={
#                     "atts": "", "price": "", "brand": "", "sortby": -1,
#                     "keywords": term, "delivery": "", "pagetype": "search",
#                     "pageno": 1, "disease_id": "", "categoryid": "",
#                     "appstring": "", "rating": "", "weight": "", "gst": ""
#                 },
#                 headers={
#                     "X-Requested-With": "XMLHttpRequest",
#                     "Content-Type": "application/json",
#                     "User-Agent": "Mozilla/5.0",
#                     "Origin": "https://www.healthmug.com",
#                     "Referer": "https://www.healthmug.com/",
#                 },
#                 timeout=2.5,
#             )
#             if resp2.ok:
#                 items = ((resp2.json().get("itemlist") or {}).get("items")) or []
#                 for pr in items[:15]:
#                     name = (pr.get("name") or "").strip()
#                     if name and name.lower() not in seen_names:
#                         seen_names.add(name.lower())
#                         price = pr.get("price") or pr.get("mrp")
#                         mrp = pr.get("mrp") or price
#                         candidates.append({
#                             "name": name,
#                             "price": int(price) if price is not None else None,
#                             "mrp": int(mrp) if mrp is not None else None,
#                         })
#         except Exception:
#             pass
#
#     return candidates
#
#
# def _filter_candidates_by_core_words(
#     candidates: list[dict],
#     core_words: list[str],
#     acceptable_per_core: list[set[str]]
# ) -> list[dict]:
#     import difflib
#     matched = []
#     for cand in candidates:
#         cand_name = cand["name"]
#         cand_lower = cand_name.lower()
#         cand_tokens = re.findall(r"\w+", cand_lower)
#         all_core_match = True
#         for idx, cw in enumerate(core_words):
#             accepted_set = acceptable_per_core[idx]
#             token_matched = False
#             for ct in cand_tokens:
#                 if ct in accepted_set or (len(cw) >= 4 and any(ct.startswith(a) for a in accepted_set)):
#                     token_matched = True
#                     break
#                 if len(cw) >= 4 and len(ct) >= 4 and (ct[0] == cw[0] or ct[:2] in {a[:2] for a in accepted_set}):
#                     if difflib.SequenceMatcher(None, cw, ct).ratio() >= 0.74:
#                         token_matched = True
#                         break
#             if not token_matched:
#                 all_core_match = False
#                 break
#         if all_core_match:
#             matched.append(cand)
#     return matched
#
#
# def search_healthmug_catalog(product_query: str) -> tuple[bool, str, list[dict], bool]:
#     """
#     Searches live https://www.healthmug.com/ catalog via its official API and verifies
#     whether the product exists, returning live prices and whether the query is for a
#     specific product vs a general category/range.
#     Returns: (is_available, best_display_name, matched_product_dicts, is_specific_product)
#     """
#     corrected_query = apply_stt_product_corrections(product_query)
#     clean_q = re.sub(r"[^\w\s\u0900-\u097F\-]", " ", corrected_query).strip()
#     lower_q = clean_q.lower()
#     words = [w for w in lower_q.split() if len(w) >= 2]
#
#     if not words:
#         return False, product_query, [], False
#
#     if lower_q in _CATALOG_SEARCH_CACHE:
#         return _CATALOG_SEARCH_CACHE[lower_q]
#
#     # 1. Immediately reject non-pharmacy items (e.g., bicycle, cycle, laptop, car, shoes, football, bat)
#     for w in words:
#         if w in NON_PHARMACY_BLOCKLIST or w.rstrip("s") in NON_PHARMACY_BLOCKLIST:
#             res = (False, clean_q, [], False)
#             _CATALOG_SEARCH_CACHE[lower_q] = res
#             return res
#     for phrase in NON_PHARMACY_BLOCKLIST:
#         if " " in phrase and phrase in lower_q:
#             res = (False, clean_q, [], False)
#             _CATALOG_SEARCH_CACHE[lower_q] = res
#             return res
#
#     # 2. Check known curated fast-path products first
#     for key, item in HEALTHMUG_PRODUCTS.items():
#         if key in lower_q and len(words) <= 3:
#             prod_dict = {"name": item["name"], "price": item["price"], "mrp": item["price"]}
#             is_spec = key not in ("ashwagandha",) or len(words) >= 2
#             res = (True, item["name"], [prod_dict], is_spec)
#             _CATALOG_SEARCH_CACHE[lower_q] = res
#             return res
#
#     # 3. Extract core product nouns (excluding generic form/modifier words like 'ayurvedic', 'tablet', 'syrup')
#     core_words = [w for w in words if w not in GENERIC_MODIFIERS]
#     if not core_words:
#         core_words = words
#
#     search_terms_to_try = []
#     for t in [clean_q, " ".join(core_words)]:
#         if t and t.lower() not in [x.lower() for x in search_terms_to_try]:
#             search_terms_to_try.append(t)
#
#     if len(core_words) == 2:
#         joined = "".join(core_words)
#         if joined.lower() not in [x.lower() for x in search_terms_to_try]:
#             search_terms_to_try.append(joined)
#
#     for cw in core_words:
#         for var in generate_phonetic_variants(cw):
#             var_q = " ".join([var if w == cw else w for w in core_words])
#             if var_q.lower() not in [x.lower() for x in search_terms_to_try]:
#                 search_terms_to_try.append(var_q)
#
#     acceptable_per_core: list[set[str]] = []
#     for cw in core_words:
#         s = {cw, cw.rstrip("s"), f"{cw}s"}
#         for var in generate_phonetic_variants(cw):
#             s.add(var)
#             s.add(var.rstrip("s"))
#         acceptable_per_core.append(s)
#
#     # Determine if query is a broad category (e.g. "multivitamin tablet", "creatine powder", "Ayurvedic protein")
#     is_broad_category = len(core_words) == 1 and core_words[0] in GENERAL_CATEGORY_WORDS
#
#     # 4. Query HealthMug's live catalog API
#     for term in search_terms_to_try[:6]:
#         candidates = _query_healthmug_predictions_api(term, include_full_list=is_broad_category)
#         matched = _filter_candidates_by_core_words(candidates, core_words, acceptable_per_core)
#         if not matched and not is_broad_category:
#             # Try full product list if predictions didn't contain a core match with price
#             candidates = _query_healthmug_predictions_api(term, include_full_list=True)
#             matched = _filter_candidates_by_core_words(candidates, core_words, acceptable_per_core)
#
#         if matched:
#             # Prioritize single-pack items over multi-pack combos (e.g. avoid "Pack of 3" when quoting single item price)
#             single_packs = [
#                 m for m in matched
#                 if not re.search(r"\bpack\s+of\s+[2-9]|\bcombo\b", m["name"], flags=re.I)
#             ]
#             ordered_matches = (single_packs + [m for m in matched if m not in single_packs])[:8]
#
#             # Count unique base product names (ignoring size/pack parentheses)
#             base_names = {re.sub(r"\s*\([^)]*\)\s*", "", m["name"]).strip().lower() for m in single_packs or ordered_matches}
#             is_specific = (not is_broad_category) or (len(base_names) == 1)
#
#             res = (True, clean_q, ordered_matches, is_specific)
#             _CATALOG_SEARCH_CACHE[lower_q] = res
#             return res
#
#     # 5. Brand + 3-letter prefix fallback (e.g. if STT heard "Himalaya Lukol" as "Himalaya lukewarm")
#     if len(core_words) >= 2 and len(core_words[1]) >= 4:
#         prefix_query = f"{core_words[0]} {core_words[1][:3]}"
#         prefix_candidates = _query_healthmug_predictions_api(prefix_query, include_full_list=False)
#         brand_prefix_matches = []
#         for cand in prefix_candidates:
#             cand_tokens = re.findall(r"\w+", cand["name"].lower())
#             if core_words[0] in cand_tokens and any(t.startswith(core_words[1][:3]) for t in cand_tokens):
#                 brand_prefix_matches.append(cand)
#         if brand_prefix_matches:
#             single_packs = [
#                 m for m in brand_prefix_matches
#                 if not re.search(r"\bpack\s+of\s+[2-9]|\bcombo\b", m["name"], flags=re.I)
#             ]
#             ordered_matches = (single_packs + [m for m in brand_prefix_matches if m not in single_packs])[:5]
#             best_title = re.sub(r"\s*\([^)]*\)\s*", "", ordered_matches[0]["name"]).strip()
#             res = (True, best_title, ordered_matches, True)
#             _CATALOG_SEARCH_CACHE[lower_q] = res
#             return res
#
#     res = (False, clean_q, [], False)
#     _CATALOG_SEARCH_CACHE[lower_q] = res
#     return res
#
#
# def clean_spoken_address(text: str) -> str:
#     """
#     Cleans leading conversational filler from a spoken address.
#     Example: "Uh, it's Amarpali River View, Greater Noida, 248142" -> "Amarpali River View, Greater Noida, 248142"
#     """
#     s = text.strip().rstrip(".।!?")
#     s = re.sub(
#         r"^(?:uh|um|well|so|yes|yeah|no|ok|okay|actually|please|sir|mam|ma'am|जी|हाँ|हां|अरे)[\s,]+",
#         "", s, flags=re.I
#     )
#     s = re.sub(
#         r"^(?:it\s+is|it's|its|my\s+(?:new\s+|delivery\s+)?address\s+is|the\s+(?:new\s+)?address\s+is|note\s+down|write\s+down|deliver\s+(?:it\s+)?(?:to|at)|मेरा\s+(?:नया\s+)?पता\s+है|मेरा\s+एड्रेस\s+है)[\s,:-]*",
#         "", s, flags=re.I
#     )
#     s = re.sub(
#         r"^(?:uh|um|it\s+is|it's|its)[\s,]+",
#         "", s, flags=re.I
#     )
#     return s.strip(" ,.-") or text.strip().rstrip(".।!?")
#
#
# def extract_phone_number(text: str) -> str | None:
#     """
#     Extracts a 10-digit phone number from digits or spoken number words in customer_text.
#     """
#     norm_text = text.translate(HINDI_DIGITS_MAP)
#     # First check explicit 10-digit sequences (ignoring 6-digit pincodes)
#     digit_matches = re.findall(r"(?:\+?91[\s\-]*)?([6-9]\d{9})\b", re.sub(r"[\s\-]+", "", norm_text))
#     if digit_matches:
#         return digit_matches[-1]
#
#     # Also check spoken number words
#     words = re.sub(r"[,\.\-]", " ", norm_text.lower()).split()
#     runs: list[str] = []
#     cur: list[str] = []
#     mult = 1
#     for w in words:
#         if w in ("double", "डबल"):
#             mult = 2
#             continue
#         if w in ("triple", "ट्रिपल"):
#             mult = 3
#             continue
#         if w in SPOKEN_NUMBERS_MAP:
#             cur.append(SPOKEN_NUMBERS_MAP[w] * mult)
#             mult = 1
#         elif w.isdigit():
#             cur.append(w * mult)
#             mult = 1
#         else:
#             mult = 1
#             if cur:
#                 runs.append("".join(cur))
#                 cur = []
#     if cur:
#         runs.append("".join(cur))
#
#     for run in runs:
#         if len(run) >= 10:
#             return run[-10:]
#     return None
#
#
# # =========================================================
# # HEALTHMUG AI VOICE SUPPORT AGENT
# # =========================================================
#
# class HealthMugAgent:
#     """
#     HealthMug Autonomous Customer Support & Outbound Voice Assistant.
#     Supports:
#       - Intent 1: Order Status & Tracking (Demo 1)
#       - Intent 2: Delivery Delay & Ticket Creation
#       - Intent 3: Order Cancellation (with explicit confirmation)
#       - Intent 4: Return / Replacement / Damaged / Leaking / Missing / Expired (Demo 2)
#       - Intent 5: Refund Status & Escalation (Demo 4)
#       - Intent 6: Product Availability & Prescription Check + Medicine Safety Rule (Demo 3)
#       - Intent 7: Doctor Consultation Routing (Homeopathy, Ayurveda, Unani, Nutrition)
#       - Human Transfer & Return Dispute Summary (Demo 5)
#       - Outbound Calling Flows (Order Confirmation, COD Confirmation, Delivery Follow-up, Feedback)
#     """
#
#     def __init__(
#         self,
#         name: str = "Customer",
#         phone: str = "",
#         loan_id: str | None = None,
#         loan_type: str | None = "Homeopathy & Wellness",
#         emi_amount: int = 645,
#         due_date: str = "06 November",
#         overdue_days: int = 0,
#         cibil_score: int = 750,
#         call_type: str = "support",
#         lead_id: int | None = None,
#         product_name: str | None = None,
#         default_address: str | None = None,
#         **kwargs
#     ):
#         self.name = name or "Customer"
#         self.phone = phone or ""
#         self.lead_id = lead_id
#
#         # Map order fields seamlessly onto Lead columns & preserve compatibility attributes
#         if "vijay" in (name or "").lower():
#             self.order_id = "HM78453"
#         elif "shubham" in (name or "").lower():
#             self.order_id = "HM82719"
#         else:
#             self.order_id = loan_id if (loan_id and str(loan_id).upper().startswith("HM")) else "HM78453"
#         self.loan_id = self.order_id
#         self.category = loan_type or "Homeopathy & Wellness"
#         self.loan_type = self.category
#         self.order_amount = int(emi_amount or 645)
#         self.emi_amount = self.order_amount
#         self.expected_delivery = due_date or "6 November"
#         self.due_date = self.expected_delivery
#         self.overdue_days = int(overdue_days or 0)
#         self.cibil_score = int(cibil_score or 750)
#         self.payment_commitment_date = None
#         self.payment_mode_preference = None
#         self.product_name = product_name or (
#             "Dr. Reckeweg R89 Hair Care Drops & Arnica Montana" if "vijay" in (name or "").lower() else "ABC Syrup (200ml) & Telmisartan 40 mg"
#         )
#         
#         self.default_address = default_address or (
#             "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309" if "vijay" in (name or "").lower() else "Flat 402, Lotus Tower, Sector 62, Noida, Uttar Pradesh"
#         )
#         self.confirmed_address = kwargs.get("confirmed_address")
#         self.confirmed_phone = kwargs.get("confirmed_phone")
#
#         # Normalize call_type: 'support' (inbound/helpdesk) vs 'outbound' (order confirmation)
#         raw_type = (call_type or "support").lower()
#         if raw_type in ("soft", "support", "inbound"):
#             self.call_type = "support"
#             self.speaker = "priya"   # Polite, natural female customer support voice
#         else:
#             self.call_type = "outbound"
#             self.speaker = "kabir"   # Clear, authoritative male outbound specialist voice
#
#         self.state = "greeting"
#         self.current_language = "en"
#         self.intent = None
#         self.awaiting = None
#         self.collected_order_id = None
#         self.collected_product = None
#         self.collected_issue = None
#         self.matched_catalog_items = []
#         self.pending_purchase_address = None
#         self.pending_purchase_phone = None
#         self.unrecognized_count = 0
#         self.messages = []
#
#     def _is_customer_own_order(self, oid: str | None) -> bool:
#         """
#         Verifies whether the given Order ID actually belongs to this customer.
#         Prevents telling status for another customer's order (e.g., Shubham's HM82719 when Vijay calls)
#         or randomly guessed Order IDs.
#         """
#         if not oid:
#             return False
#         norm_oid = oid.strip().upper()
#         if norm_oid == self.order_id.upper():
#             return True
#         order_info = HEALTHMUG_ORDERS.get(norm_oid)
#         if not order_info:
#             return False
#         owner = (order_info.get("owner") or "").lower()
#         if owner and owner != "demo":
#             return owner in (self.name or "").lower() or (self.name or "").lower() in owner
#         return False
#
#     def _save_db(
#         self,
#         status: str | None = None,
#         resolution: str | None = None,
#         ticket_ref: str | None = None,
#         order_id: str | None = None,
#         confirmed_address: str | None = None,
#         confirmed_phone: str | None = None,
#         product_name: str | None = None
#     ):
#         update_kwargs = {
#             "notes": json.dumps(self.messages, ensure_ascii=False)
#         }
#         if status:
#             update_kwargs["status"] = status
#         if resolution:
#             update_kwargs["payment_commitment_date"] = resolution
#         if ticket_ref:
#             update_kwargs["payment_mode_preference"] = ticket_ref
#         if confirmed_address is not None:
#             self.confirmed_address = confirmed_address
#             update_kwargs["confirmed_address"] = confirmed_address
#         if confirmed_phone is not None:
#             self.confirmed_phone = confirmed_phone
#             update_kwargs["confirmed_phone"] = confirmed_phone
#         if product_name is not None:
#             self.product_name = product_name
#             update_kwargs["product_name"] = product_name
#         # Never overwrite the customer's assigned loan_id/order_id column with spoken guesses
#         update_lead_db(self.lead_id, **update_kwargs)
#
#     # =====================================================
#     # OPENING GREETING
#     # =====================================================
#     @classmethod
#     def build_greeting(
#         cls,
#         name: str = "Customer",
#         loan_type: str = "",
#         emi_amount: int = 645,
#         due_date: str = "",
#         overdue_days: int = 0,
#         call_type: str = "support",
#         order_id: str | None = None,
#         product_name: str | None = None,
#         default_address: str | None = None
#     ) -> str:
#         c_type = (call_type or "support").lower()
#         prod = product_name or (
#             "Dr. Reckeweg R89 Hair Care Drops & Arnica Montana" if "vijay" in (name or "").lower() else "ABC Syrup (200ml) & Telmisartan 40 mg"
#         )
#         if c_type in ("outbound", "hot"):
#             return (
#                 f"Hello, this is HealthMug calling regarding your order for {prod}. "
#                 f"Am I speaking with {name}?"
#             )
#         return (
#             "Hello, thank you for calling HealthMug. "
#             "I'm HealthMug's AI support assistant. How may I help you today?"
#         )
#
#     def start(self) -> str:
#         self.state = "active"
#         self.current_language = "en"
#         if self.call_type == "outbound":
#             self.intent = "outbound_confirm"
#             self.awaiting = "outbound_identity"
#         greeting = self.build_greeting(
#             name=self.name,
#             call_type=self.call_type,
#             order_id=self.order_id,
#             product_name=self.product_name,
#             default_address=self.default_address
#         )
#         self.messages.append({"role": "assistant", "content": greeting})
#         self._save_db()
#         return greeting
#
#     # =====================================================
#     # MAIN CONVERSATION PROCESSOR
#     # =====================================================
#     def process(self, customer_text: str) -> str:
#         if self.state == "closed":
#             if self.current_language == "hi":
#                 return "HealthMug में कॉल करने के लिए धन्यवाद। आपका दिन शुभ हो! [CALL_END]"
#             return "Thank you for calling HealthMug. Have a wonderful day! [CALL_END]"
#
#         if not customer_text or not customer_text.strip():
#             if self.current_language == "hi":
#                 return "माफ़ कीजिए, आपकी आवाज़ साफ़ नहीं आई। क्या आप दोबारा बता सकते हैं?"
#             return "Pardon me, I didn't catch that. Could you please repeat?"
#
#         cleaned = normalize_transcript(customer_text)
#         lower = cleaned.lower()
#
#         self.messages.append({"role": "user", "content": customer_text.strip()})
#
#         # =================================================
#         # EXPLICIT LANGUAGE SWITCH HANDLER (Bug 3)
#         # Default language is English ("en"). Switch ONLY when requested.
#         # =================================================
#         requested_lang = check_language_switch_request(customer_text)
#         if requested_lang == "hi":
#             self.current_language = "hi"
#             reply = "ठीक है सर, हम हिंदी में बात करते हैं।"
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db()
#             return reply
#         elif requested_lang == "en":
#             self.current_language = "en"
#             reply = "Okay sir, we can continue in English."
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db()
#             return reply
#
#         # Extract Order ID if mentioned in this turn
#         extracted_oid = extract_order_id(customer_text)
#         if extracted_oid:
#             self.collected_order_id = extracted_oid
#
#         # =================================================
#         # HANDLE SUPPORT TEAM CONFIRMATION FOR UNMATCHED / OTHER CUSTOMER ORDER (Bug 2)
#         # =================================================
#         if self.awaiting == "no_order_support_confirm":
#             if is_affirmative(customer_text) or any(w in lower for w in ["talk", "support", "connect", "बात", "कराओ", "सपोर्ट"]):
#                 self.state = "closed"
#                 if self.current_language == "hi":
#                     reply = "हमारी टीम बहुत जल्द आपसे संपर्क करेगी। HealthMug में कॉल करने के लिए धन्यवाद! [CALL_END]"
#                 else:
#                     reply = "Our team will reach out to you very soon. Thank you for calling HealthMug! [CALL_END]"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(status="support_callback_scheduled", resolution="Support Team Will Reach Out")
#                 return reply
#             elif is_negative_or_done(customer_text) or any(w in lower for w in ["no", "nahi", "नहीं", "मत"]):
#                 self.awaiting = "closing_confirm"
#                 if self.current_language == "hi":
#                     reply = "क्या मैं आपकी किसी और चीज़ में मदद कर सकती हूँ?"
#                 else:
#                     reply = "Is there anything else I can help you with?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         # =================================================
#         # OUTBOUND CALL CONFIRMATION & ADDRESS FLOW
#         # =================================================
#         if self.call_type == "outbound" and self.awaiting == "outbound_identity":
#             if is_affirmative(customer_text) or self.name.lower() in lower or any(w in lower for w in ["speaking", "talking", "haan", "bol raha", "bol rahi", "यस", "हाँ", "बोल रहा"]):
#                 self.awaiting = "address_confirm"
#                 if self.current_language == "hi":
#                     reply = (
#                         f"धन्यवाद {self.name} जी। हमारे पास आपका डिलीवरी पता {self.default_address} और संपर्क नंबर {self.phone} दर्ज है। "
#                         f"क्या यह डिलीवरी पता सही है?"
#                     )
#                 else:
#                     reply = (
#                         f"Thank you {self.name}. We have your delivery address as {self.default_address} and contact number {self.phone}. "
#                         f"Can you please confirm if this delivery address is correct?"
#                     )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         if self.call_type == "outbound" and self.awaiting == "address_confirm":
#             if is_affirmative(customer_text):
#                 self.state = "closed"
#                 if self.current_language == "hi":
#                     reply = (
#                         f"पता और नंबर कन्फर्म करने के लिए धन्यवाद। आपका {self.product_name} का ऑर्डर कन्फर्म हो गया है और जल्द ही डिलीवर कर दिया जाएगा। "
#                         f"HealthMug चुनने के लिए धन्यवाद! [CALL_END]"
#                     )
#                 else:
#                     reply = (
#                         f"Thank you for confirming your address and number. Your order for {self.product_name} is confirmed and will be delivered shortly. "
#                         f"Thank you for choosing HealthMug! [CALL_END]"
#                     )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(
#                     status="order_confirmed",
#                     resolution=f"Address Confirmed: {self.default_address}",
#                     confirmed_address=self.default_address,
#                     confirmed_phone=self.phone
#                 )
#                 return reply
#             elif is_negative_or_done(customer_text) or any(w in lower for w in ["no", "nahi", "not", "wrong", "galat", "गलत", "नहीं", "बदलना"]):
#                 self.awaiting = "new_address_input"
#                 reply = (
#                     "कृपया अपना नया पता बताइए।"
#                     if self.current_language == "hi" else
#                     "Please tell me your new address."
#                 )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         if self.call_type == "outbound" and self.awaiting == "new_address_input":
#             new_addr = clean_spoken_address(customer_text)
#             self.state = "closed"
#             if self.current_language == "hi":
#                 reply = (
#                     f"धन्यवाद, मैंने आपके {self.product_name} के ऑर्डर के लिए आपका नया पता {new_addr} और नंबर {self.phone} अपडेट और कन्फर्म कर लिया है। "
#                     f"HealthMug चुनने के लिए धन्यवाद! [CALL_END]"
#                 )
#             else:
#                 reply = (
#                     f"Thank you. I have updated and confirmed your new address as {new_addr} and number {self.phone}. "
#                     f"Your order for {self.product_name} will be delivered there. Thank you for choosing HealthMug! [CALL_END]"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(
#                 status="address_updated",
#                 resolution=f"New Address: {new_addr}",
#                 confirmed_address=new_addr,
#                 confirmed_phone=self.phone
#             )
#             return reply
#
#         # =================================================
#         # SUPPORT CALL ADDRESS CONFIRMATION & UPDATE FLOW
#         # =================================================
#         if self.awaiting == "support_address_confirm":
#             if any(w in lower for w in ["no", "nahi", "not", "wrong", "galat", "गलत", "नहीं", "बदलना"]) or is_negative_or_done(customer_text):
#                 self.awaiting = "support_new_address_input"
#                 reply = (
#                     "कृपया अपना नया पता बताइए।"
#                     if self.current_language == "hi" else
#                     "Please tell me your new address."
#                 )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#             elif is_affirmative(customer_text) or any(w in lower for w in ["today", "it's today", "its today"]):
#                 self.awaiting = "closing_confirm"
#                 if self.current_language == "hi":
#                     reply = (
#                         f"पता कन्फर्म करने के लिए धन्यवाद। आपका {self.product_name} का ऑर्डर रास्ते में है "
#                         f"और इसकी संभावित डिलीवरी तारीख {self.due_date} है। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                     )
#                 else:
#                     reply = (
#                         f"Thank you for confirming your address. Your order for {self.product_name} is currently in transit "
#                         f"and the expected delivery date is {self.expected_delivery}. Is there anything else I can help you with?"
#                     )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(
#                     status="in_transit",
#                     resolution=f"In Transit (ETA: {self.expected_delivery})",
#                     confirmed_address=self.default_address,
#                     confirmed_phone=self.phone
#                 )
#                 return reply
#
#         if self.awaiting == "support_new_address_input":
#             new_addr = clean_spoken_address(customer_text)
#             self.awaiting = "closing_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"धन्यवाद, मैंने आपका नया डिलीवरी पता {new_addr} अपडेट और कन्फर्म कर लिया है। "
#                     f"आपका {self.product_name} का ऑर्डर {self.due_date} को इसी पते पर डिलीवर किया जाएगा। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                 )
#             else:
#                 reply = (
#                     f"Thank you. I have updated and confirmed your new address as {new_addr}. "
#                     f"Your order for {self.product_name} will be delivered to this address on {self.expected_delivery}. Is there anything else I can help you with?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(
#                 status="address_updated",
#                 resolution=f"Address Updated: {new_addr}",
#                 confirmed_address=new_addr,
#                 confirmed_phone=self.phone
#             )
#             return reply
#
#         # =================================================
#         # PRODUCT PURCHASE CONFIRMATION & DETAILS FLOW
#         # =================================================
#         if self.awaiting == "purchase_confirm":
#             # If the customer asks about price / rate / cost of the product just discussed
#             is_asking_new_prod = any(
#                 p in lower for p in ["do you have", "can i have", "can i get", "want to buy a ", "want to buy an ", "want a "]
#             )
#             if not is_asking_new_prod and any(
#                 w in lower for w in ["rate", "price", "prize", "cost", "how much", "kitne", "कितने", "कीमत", "प्राइस", "रेट"]
#             ):
#                 priced_items = [p for p in self.matched_catalog_items if isinstance(p, dict) and p.get("price")]
#                 if priced_items:
#                     if getattr(self, "is_specific_product", False) or len(priced_items) == 1:
#                         top = priced_items[0]
#                         if self.current_language == "hi":
#                             reply = f"{top['name']} की कीमत ₹{top['price']} है। क्या आप इसे खरीदना चाहेंगे?"
#                         else:
#                             reply = f"The price of {top['name']} is ₹{top['price']}. Would you like to purchase it?"
#                     else:
#                         prices = [p["price"] for p in priced_items]
#                         min_p, max_p = min(prices), max(prices)
#                         examples = ", ".join([f"{p['name']} at ₹{p['price']}" for p in priced_items[:2]])
#                         if self.current_language == "hi":
#                             reply = f"इसकी कीमत ₹{min_p} से ₹{max_p} की रेंज में है, जैसे {examples}। क्या आप इसे खरीदना चाहेंगे?"
#                         else:
#                             reply = f"The price ranges from ₹{min_p} to ₹{max_p}, including options like {examples}. Would you like to purchase it?"
#                     self.messages.append({"role": "assistant", "content": reply})
#                     self._save_db()
#                     return reply
#
#             # If the customer asks to suggest / recommend options or brands from the matched catalog
#             if any(w in lower for w in ["suggest", "recommend", "which one", "options", "brands", "tell me which", "कौन सा", "सजेस्ट", "बताइए"]):
#                 top_items = self.matched_catalog_items[:3] if self.matched_catalog_items else []
#                 formatted = []
#                 for it in top_items:
#                     if isinstance(it, dict):
#                         if it.get("price"):
#                             formatted.append(f"{it['name']} at ₹{it['price']}")
#                         else:
#                             formatted.append(it["name"])
#                     else:
#                         formatted.append(str(it))
#                 items_str = ", ".join(formatted) if formatted else (self.collected_product or "this product")
#                 if self.current_language == "hi":
#                     reply = f"हमारे पास {items_str} उपलब्ध हैं। क्या आप इसे खरीदना चाहेंगे?"
#                 else:
#                     reply = f"We have options like {items_str} available on HealthMug. Would you like to purchase it?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#             # If customer wants to buy / confirms purchase of the current product (and isn't asking about a new product)
#             is_new_product_inquiry = any(
#                 p in lower for p in ["do you have", "can i have", "can i get", "available", "want to buy a ", "want to buy an "]
#             )
#             if not is_new_product_inquiry and (
#                 is_affirmative(customer_text) or any(w in lower for w in ["buy it", "purchase it", "order it", "want it", "go ahead", "खरीदना", "बुक कर", "चाहिए"])
#             ):
#                 self.awaiting = "purchase_details_input"
#                 if self.current_language == "hi":
#                     reply = "कृपया ऑर्डर बुक करने के लिए अपना डिलीवरी पता और संपर्क नंबर बताइए।"
#                 else:
#                     reply = "Please tell me your delivery address and phone number to place the order."
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(status="purchase_initiated")
#                 return reply
#             # If customer declines purchase (and is not asking to check another product)
#             if (any(w in lower for w in ["no", "nahi", "not now", "later", "नहीं", "मत"]) or is_negative_or_done(customer_text)) and not any(
#                 w in lower for w in ["have", "available", "check", "search", "website", "other", "another"]
#             ):
#                 self.awaiting = "closing_confirm"
#                 if self.current_language == "hi":
#                     reply = "ठीक है, कोई बात नहीं। क्या मैं आपकी किसी और चीज़ में मदद कर सकती हूँ?"
#                 else:
#                     reply = "Alright, no problem. Is there anything else I can help you with?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         if self.awaiting == "purchase_details_input":
#             extracted_phone = extract_phone_number(customer_text)
#             use_same_phone = any(w in lower for w in ["same number", "this number", "registered number", "यही नंबर", "उसी नंबर"])
#             use_same_addr = any(w in lower for w in ["same address", "default address", "registered address", "यही पता", "उसी पते"])
#
#             # Remove phone digits and phone labels from text to isolate address
#             addr_text = re.sub(r"(?:and\s+)?(?:my\s+)?(?:phone|mobile|contact)?\s*(?:number|no\.?)?\s*(?:is\s*)?(?:\+?91[\s\-]*)?[6-9]\d{9}\b", "", customer_text, flags=re.I)
#             addr_text = clean_spoken_address(addr_text)
#
#             if use_same_addr:
#                 addr_text = self.confirmed_address or self.default_address
#
#             final_phone = extracted_phone or (self.phone if use_same_phone else None)
#             has_valid_addr = bool(addr_text and len(addr_text.split()) >= 2 and not addr_text.isdigit())
#
#             if has_valid_addr and final_phone:
#                 prod = self.collected_product or self.product_name
#                 self.awaiting = "closing_confirm"
#                 if self.current_language == "hi":
#                     reply = (
#                         f"धन्यवाद! मैंने {prod} के लिए आपका पता {addr_text} और नंबर {final_phone} नोट कर लिया है। "
#                         f"आप वेबसाइट के माध्यम से या अपने नंबर पर भेजे गए लिंक से पेमेंट कर सकते हैं। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                     )
#                 else:
#                     reply = (
#                         f"Thank you! I have noted your details with address {addr_text} and number {final_phone} for {prod}. "
#                         f"You can pay through the website or by the link sent on your number. Is there anything else I can help you with?"
#                     )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(
#                     status="order_confirmed",
#                     resolution=f"New Order: {prod} ({addr_text})",
#                     confirmed_address=addr_text,
#                     confirmed_phone=final_phone,
#                     product_name=prod
#                 )
#                 return reply
#             elif has_valid_addr and not final_phone:
#                 self.pending_purchase_address = addr_text
#                 self.awaiting = "purchase_phone_input"
#                 if self.current_language == "hi":
#                     reply = "धन्यवाद। कृपया अपना संपर्क नंबर भी बताइए।"
#                 else:
#                     reply = "Thank you. Please also tell me your contact number."
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(confirmed_address=addr_text)
#                 return reply
#             elif final_phone and not has_valid_addr:
#                 self.pending_purchase_phone = final_phone
#                 self.awaiting = "purchase_address_input"
#                 if self.current_language == "hi":
#                     reply = "धन्यवाद। कृपया अपना डिलीवरी पता बताइए।"
#                 else:
#                     reply = "Thank you. Please also tell me your delivery address."
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(confirmed_phone=final_phone)
#                 return reply
#             else:
#                 # Fallback if customer gave a short address without phone
#                 self.pending_purchase_address = addr_text or (self.confirmed_address or self.default_address)
#                 self.awaiting = "purchase_phone_input"
#                 if self.current_language == "hi":
#                     reply = "धन्यवाद। कृपया अपना 10 अंकों का मोबाइल नंबर बताइए।"
#                 else:
#                     reply = "Thank you. Please tell me your contact number."
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         if self.awaiting == "purchase_phone_input":
#             extracted_phone = extract_phone_number(customer_text)
#             final_phone = extracted_phone or self.phone or customer_text.strip().rstrip(".।!?")
#             final_addr = self.pending_purchase_address or self.confirmed_address or self.default_address
#             prod = self.collected_product or self.product_name
#             self.awaiting = "closing_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"धन्यवाद! मैंने {prod} के लिए आपका पता {final_addr} और नंबर {final_phone} नोट कर लिया है। "
#                     f"आप वेबसाइट के माध्यम से या अपने नंबर पर भेजे गए लिंक से पेमेंट कर सकते हैं। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                 )
#             else:
#                 reply = (
#                     f"Thank you! I have noted your details with address {final_addr} and number {final_phone} for {prod}. "
#                     f"You can pay through the website or by the link sent on your number. Is there anything else I can help you with?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(
#                 status="order_confirmed",
#                 resolution=f"New Order: {prod} ({final_addr})",
#                 confirmed_address=final_addr,
#                 confirmed_phone=final_phone,
#                 product_name=prod
#             )
#             return reply
#
#         if self.awaiting == "purchase_address_input":
#             final_addr = clean_spoken_address(customer_text) or self.confirmed_address or self.default_address
#             final_phone = self.pending_purchase_phone or self.phone
#             prod = self.collected_product or self.product_name
#             self.awaiting = "closing_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"धन्यवाद! मैंने {prod} के लिए आपका पता {final_addr} और नंबर {final_phone} नोट कर लिया है। "
#                     f"आप वेबसाइट के माध्यम से या अपने नंबर पर भेजे गए लिंक से पेमेंट कर सकते हैं। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                 )
#             else:
#                 reply = (
#                     f"Thank you! I have noted your details with address {final_addr} and number {final_phone} for {prod}. "
#                     f"You can pay through the website or by the link sent on your number. Is there anything else I can help you with?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(
#                 status="order_confirmed",
#                 resolution=f"New Order: {prod} ({final_addr})",
#                 confirmed_address=final_addr,
#                 confirmed_phone=final_phone,
#                 product_name=prod
#             )
#             return reply
#
#         # =================================================
#         # HANDLE PRIORITY / EARLY DELIVERY CONFIRMATION (Fast 0.001s Path)
#         # =================================================
#         if self.awaiting == "priority_delivery_confirm":
#             self.awaiting = "closing_confirm"
#             if is_affirmative(customer_text) or any(w in lower for w in ["पहुँचा", "कर दो", "forward", "please"]):
#                 if self.current_language == "hi":
#                     reply = "मैंने आपकी जल्दी डिलीवरी का अनुरोध हमारी टीम तक पहुँचा दिया है। क्या मैं आपकी किसी और चीज़ में मदद कर सकती हूँ?"
#                 else:
#                     reply = "I have forwarded your priority delivery request to our team. Is there anything else I can help you with?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(status="followup_logged", resolution="Priority Delivery Request Forwarded")
#                 return reply
#             else:
#                 if self.current_language == "hi":
#                     reply = "ठीक है। क्या मैं आपकी किसी और चीज़ में मदद कर सकती हूँ?"
#                 else:
#                     reply = "Alright. Is there anything else I can help you with?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         # =================================================
#         # SECURITY & PRIVACY GUARD (OTP / PIN / CVV / PASSWORD)
#         # =================================================
#         if any(w in lower for w in ["otp", "upi pin", "cvv", "atm pin", "card pin"]):
#             reply = (
#                 "असुरक्षित जानकारी शेयर न करें। HealthMug कभी भी आपसे OTP, UPI PIN, या कार्ड CVV नहीं मांगता है। मैं बिना इसके आपकी मदद कर सकती हूँ।"
#                 if self.current_language == "hi" else
#                 "Please do not share sensitive credentials. HealthMug will never ask for your OTP, UPI PIN, CVV, or password. How else may I assist you?"
#             )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db()
#             return reply
#
#         # =================================================
#         # SUPPORT CALLBACK SCHEDULING & HUMAN ESCALATION
#         # =================================================
#         if any(w in lower for w in [
#             "schedule a call", "schedule me a call", "schedule one call", "schedule call",
#             "call with your support", "call with your customer support", "call from support",
#             "callback", "call back", "arrange a call", "सपोर्ट टीम से कॉल", "कॉल शेड्यूल"
#         ]):
#             self.awaiting = "closing_confirm"
#             if self.current_language == "hi":
#                 reply = "जी बिल्कुल! मैंने हमारी कस्टमर सपोर्ट टीम के साथ आपकी कॉल शेड्यूल कर दी है। हमारी टीम बहुत जल्द आपसे संपर्क करेगी। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#             else:
#                 reply = "Certainly! I have scheduled a callback with our customer support team for you. Our team will reach out to you very soon. Is there anything else I can help you with?"
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="support_callback_scheduled", resolution="Support Callback Scheduled")
#             return reply
#
#         if any(w in lower for w in [
#             "rejected my return", "speak to somebody", "talk to human", "human agent",
#             "talk to a person", "speak to manager", "senior", "supervisor", "worst service",
#             "रिटर्न रिजेक्ट", "एजेंट से बात", "इंसान से बात", "सीनियर से बात", "मैनेजर से बात", "कस्टमर केयर से बात"
#         ]):
#             return self._handle_human_transfer_request(customer_text, lower, extracted_oid)
#
#         # =================================================
#         # CHECK TOP-LEVEL NEW INTENTS (Allows switching intents seamlessly)
#         # =================================================
#
#         # 1. MEDICAL SAFETY RULE & DOCTOR CONSULTATION (Demo Conversation 3 & Intent 7)
#         if any(w in lower for w in [
#             "blood pressure", "high bp", "fever", "headache", "which medicine should i",
#             "suggest a medicine", "recommend a medicine", "what medicine to take", "stomach pain",
#             "diabetes medicine", "cough medicine", "बीपी", "ब्लड प्रेशर", "बुखार", "सिरदर्द",
#             "कौन सी दवा लूँ", "कौन सी दवा लेनी चाहिए", "दवा बताइए", "बीमारी"
#         ]):
#             self.intent = "medical_safety"
#             self.awaiting = "prescription_check"
#             if self.current_language == "hi":
#                 reply = (
#                     "मैं डॉक्टर द्वारा पहले से लिखी गई दवा की उपलब्धता चेक करने में आपकी मदद कर सकती हूँ, "
#                     "लेकिन मैं किसी बीमारी का निदान या दवा का सुझाव नहीं दे सकती। यदि आपको डॉक्टरी सलाह चाहिए, "
#                     "तो मैं आपको HealthMug के डॉक्टर कंसल्टेशन सर्विस से जोड़ सकती हूँ।"
#                 )
#             else:
#                 reply = (
#                     "I can help you check the availability of a medicine already prescribed to you, "
#                     "but I can't diagnose a condition or prescribe medication. "
#                     "If you'd like medical advice, I can help direct you to an appropriate healthcare professional."
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="medical_query", resolution="Medical Safety Rule Applied")
#             return reply
#
#         # Check if customer says they already have a prescription (Demo 3 Turn 2)
#         if any(w in lower for w in [
#             "already have a prescription", "have a prescription", "doctor prescribed",
#             "my prescription", "प्रिस्क्रिप्शन है", "डॉक्टर का पर्चा", "डॉक्टर ने लिखी है", "पर्चा है"
#         ]):
#             self.intent = "product_availability"
#             self.awaiting = "prescription_medicine_name"
#             if self.current_language == "hi":
#                 reply = "जी बिल्कुल। कृपया अपने प्रिस्क्रिप्शन पर लिखी दवा का सटीक नाम और पावर बताइए।"
#             else:
#                 reply = "Certainly. Please tell me the exact medicine name and strength written on your prescription."
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="prescription_inquiry")
#             return reply
#
#         # 2. DOCTOR CONSULTATION BOOKING (Intent 7)
#         if any(w in lower for w in [
#             "doctor consultation", "consult a doctor", "homeopathy doctor", "ayurveda doctor",
#             "unani", "dietician", "nutritionist", "डॉक्टर से परामर्श", "डॉक्टर से बात", "होम्योपैथी डॉक्टर", "आयुर्वेद डॉक्टर"
#         ]):
#             self.intent = "doctor_consultation"
#             self.awaiting = "consultation_details"
#             if self.current_language == "hi":
#                 reply = (
#                     "जी, मैं आपको HealthMug की डॉक्टर कंसल्टेशन सर्विस से जोड़ सकती हूँ, "
#                     "जहाँ होम्योपैथी, आयुर्वेद, यूनानी और न्यूट्रिशन विशेषज्ञ उपलब्ध हैं। "
#                     "आप किस श्रेणी के डॉक्टर से परामर्श लेना चाहेंगे?"
#                 )
#             else:
#                 reply = (
#                     "I can help connect you with HealthMug's doctor consultation service across "
#                     "Homeopathy, Ayurveda, Unani, and Nutrition. Which consultation category would you prefer?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="consultation_requested", resolution="Doctor Consultation Inquiry")
#             return reply
#
#         # 3. DAMAGED / LEAKING / WRONG / MISSING / EXPIRED PRODUCT (Demo Conversation 2 & Intent 4)
#         if any(w in lower for w in [
#             "leaking", "leaked", "damaged", "broken", "wrong medicine", "wrong product",
#             "missing product", "item missing", "expired", "near expiry", "defective",
#             "लीक", "टूटी", "टूटा", "डैमेज", "खराब", "गलत दवा", "गलत प्रोडक्ट", "गायब", "कम है", "एक्सपायर"
#         ]):
#             self.intent = "return_replacement"
#             if "leak" in lower or "लीक" in customer_text or "damag" in lower or "डैमेज" in customer_text or "टूट" in customer_text:
#                 self.collected_issue = "Damaged / Leaking product"
#             elif "wrong" in lower or "गलत" in customer_text:
#                 self.collected_issue = "Wrong product received"
#             elif "missing" in lower or "गायब" in customer_text or "कम" in customer_text:
#                 self.collected_issue = "Missing product"
#             elif "expir" in lower or "एक्सपायर" in customer_text:
#                 self.collected_issue = "Expired product"
#             else:
#                 self.collected_issue = "Product issue"
#
#             if extracted_oid:
#                 self.awaiting = "damaged_product_name"
#                 reply = (
#                     "धन्यवाद। आपके ऑर्डर में कौन सा प्रोडक्ट डैमेज या खराब हुआ है?"
#                     if self.current_language == "hi" else
#                     "Thank you. Which product in the order is damaged?"
#                 )
#             else:
#                 self.awaiting = "order_id"
#                 reply = (
#                     "मुझे इसके लिए खेद है। मैं रिप्लेसमेंट प्रोसेस में आपकी मदद करती हूँ। क्या आप अपना ऑर्डर आईडी बता सकते हैं?"
#                     if self.current_language == "hi" else
#                     "I'm sorry about that. I'll help you with the replacement process. May I have your order ID?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="issue_reported", resolution=self.collected_issue)
#             return reply
#
#         # 4. REFUND STATUS (Demo Conversation 4 & Intent 5)
#         if any(w in lower for w in [
#             "refund", "returned my medicine", "money back", "रिफंड", "पैसे वापस", "रिटर्न किया था"
#         ]):
#             self.intent = "refund_status"
#             if extracted_oid:
#                 return self._respond_refund_status(extracted_oid)
#             self.awaiting = "order_id"
#             reply = (
#                 "मैं आपके रिफंड का स्टेटस चेक कर देती हूँ। कृपया अपना ऑर्डर आईडी बताइए।"
#                 if self.current_language == "hi" else
#                 "I can check the refund status for you. Please tell me your order ID."
#             )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="refund_inquiry")
#             return reply
#
#         # 5. ORDER CANCELLATION (Intent 3)
#         if any(w in lower for w in [
#             "cancel my order", "cancel order", "want to cancel", "ऑर्डर कैंसिल", "कैंसिल करना है", "रद्द करना"
#         ]):
#             self.intent = "cancellation"
#             if extracted_oid:
#                 return self._respond_cancellation_check(extracted_oid)
#             self.awaiting = "order_id"
#             reply = (
#                 "जी, मैं ऑर्डर कैंसिलेशन चेक कर देती हूँ। कृपया अपना ऑर्डर आईडी बताइए।"
#                 if self.current_language == "hi" else
#                 "Sure, I can check if your order is eligible for cancellation. Please tell me your order ID."
#             )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="cancellation_inquiry")
#             return reply
#
#         # 6. DELIVERY DELAY (Intent 2)
#         if any(w in lower for w in [
#             "order is late", "supposed to arrive yesterday", "delayed", "still not delivered",
#             "not delivered", "not arrived", "didn't deliver", "didnt deliver", "didn't arrive",
#             "didnt arrive", "not received", "ऑर्डर लेट है", "कल आना था", "बहुत देरी हो गई", "डिलीवर नहीं हुआ"
#         ]):
#             self.intent = "order_status"
#             self.awaiting = "support_address_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"मैं आपका {self.product_name} का ऑर्डर देख पा रही हूँ। हमारे पास आपका डिलीवरी पता {self.default_address} दर्ज है। "
#                     f"क्या यह डिलीवरी पता सही है?"
#                 )
#             else:
#                 reply = (
#                     f"I can see your order for {self.product_name}. We have your delivery address as {self.default_address}. "
#                     f"Can you please confirm if this delivery address is correct?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="tracking_inquiry")
#             return reply
#
#         # 6B. EARLY / URGENT DELIVERY REQUEST ("mujhe 5 tak chahiye", "need it earlier", "need by 5th")
#         if any(w in lower for w in [
#             "5 तक चाहिए", "पांच तक चाहिए", "जल्दी चाहिए", "पहले चाहिए", "कल तक चाहिए",
#             "need it by", "want it by", "deliver early", "need it earlier", "urgent delivery",
#             "5 tak chahiye", "jaldi chahiye", "pehle chahiye"
#         ]):
#             self.awaiting = "priority_delivery_confirm"
#             if self.current_language == "hi":
#                 reply = "मैं समझ सकती हूँ कि आपको यह ऑर्डर जल्दी चाहिए। क्या आप चाहेंगे कि मैं आपकी इस ज़रूरत को हमारी टीम तक पहुँचा दूँ?"
#             else:
#                 reply = "I understand you need this order earlier. Would you like me to forward a priority delivery request to our team?"
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="priority_requested")
#             return reply
#
#         # 6C. PRODUCT AVAILABILITY & LIVE WEBSITE CATALOG SEARCH (Intent 6 & Demo 3 Turn 3)
#         if self.awaiting != "damaged_product_name" and not any(
#             w in lower for w in ["my order", "my product", "getting delivered", "not delivered", "not received", "track my"]
#         ) and (
#             any(w in lower for w in [
#                 "telmisartan", "abc syrup", "ashwagandha", "reckeweg", "r89",
#                 "do you have", "you guys have", "do you sell", "do you keep", "have any",
#                 "can i have", "can i get", "i want to buy", "want to buy", "want to purchase",
#                 "want to order", "i want a ", "i want an ", "is this medicine available",
#                 "available", "in stock", "or not", "price range", "in range",
#                 "search on your website", "on your website", "on healthmug", "helpmug", "healthmug",
#                 "check once again", "looking for", "ayurvedic", "homeopathic",
#                 "protein", "vitamin", "multivitamin", "shampoo", "creatine", "tablet", "tablets",
#                 "capsule", "capsules", "syrup", "drops", "powder", "himalaya", "dabur", "baidyanath",
#                 "patanjali", "sbl", "schwabe", "bakson", "allen", "wheezal", "lukol", "leukol",
#                 "bicycle", "cycle", "football", "bat",
#                 "टेलमीसार्टन", "अश्वगंधा", "उपलब्ध है", "मिलेगा", "अवेलेबल"
#             ]) or self.awaiting == "prescription_medicine_name"
#         ):
#             return self._respond_product_availability(customer_text, lower)
#
#         # 7. ORDER STATUS / TRACKING & ANOTHER ORDER CHECK
#         if any(w in lower for w in [
#             "another order", "other order", "second order", "different order", "one more order",
#             "ek aur order", "doosra order", "dusra order",
#             "मेरा दूसरा ऑर्डर", "एक और ऑर्डर", "दूसरा ऑर्डर", "दूसरा पार्सल", "और ऑर्डर"
#         ]):
#             self.intent = "order_status"
#             self.awaiting = "no_order_support_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"हमारे सिस्टम में आपके पते पर केवल {self.product_name} का ही ऑर्डर दिख रहा है। "
#                     f"क्या आप दूसरे ऑर्डर के लिए हमारी सपोर्ट टीम से बात करना चाहेंगे?"
#                 )
#             else:
#                 reply = (
#                     f"We can only see one order for {self.product_name} scheduled for your address. "
#                     f"Would you like to talk with our support team regarding another order?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="tracking_inquiry")
#             return reply
#
#         # Address change intent directly requested by customer:
#         if any(w in lower for w in [
#             "change my address", "update my address", "change address", "wrong address",
#             "एड्रेस बदलना", "पता बदलना", "पता चेंज", "नया पता", "दूसरा पता", "एड्रेस गलत", "पता गलत"
#         ]):
#             self.awaiting = "support_new_address_input"
#             reply = (
#                 "कृपया अपना नया पता बताइए।"
#                 if self.current_language == "hi" else
#                 "Please tell me your new address."
#             )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db()
#             return reply
#
#         if any(w in lower for w in [
#             "where is my order", "check my order", "haven't received", "havent received",
#             "not delivered", "not arrived", "didn't deliver", "didnt deliver", "didn't arrive",
#             "didnt arrive", "not received", "didn't get", "didnt get",
#             "check order", "delivery status", "aaj aana tha", "aaya nahi", "nahi mila", "nahi aaya",
#             "order nahi", "deliver nahi hua", "ordered some medicines", "track my order", "order status",
#             "order kab", "when my product", "getting delivered", "when will my", "when is my order",
#             "mera order", "abhi tak nahi aaya", "मेरा ऑर्डर", "ऑर्डर कहाँ है", "कब आएगा",
#             "कब तक आएगा", "पार्सल कहाँ है", "दवाइयां ऑर्डर की", "डिलीवर कब", "रिसीव हो जाएगा"
#         ]):
#             self.intent = "order_status"
#             self.awaiting = "support_address_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"मैं आपका {self.product_name} का ऑर्डर देख पा रही हूँ। हमारे पास आपका डिलीवरी पता {self.default_address} दर्ज है। "
#                     f"क्या यह डिलीवरी पता सही है?"
#                 )
#             else:
#                 reply = (
#                     f"I can see your order for {self.product_name}. We have your delivery address as {self.default_address}. "
#                     f"Can you please confirm if this delivery address is correct?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="tracking_inquiry")
#             return reply
#
#         # 8. PAYMENT DEDUCTED BUT ORDER NOT CREATED
#         if any(w in lower for w in [
#             "payment was deducted", "money deducted", "amount deducted", "order not created",
#             "पैसे कट गए", "पेमेंट कट गया", "ऑर्डर नहीं बना"
#         ]):
#             self.intent = "payment_query"
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = (
#                     "मैं आपकी चिंता समझ सकती हूँ। मैंने आपके रजिस्टर्ड मोबाइल नंबर से पेमेंट सपोर्ट टिकट दर्ज कर दिया है। "
#                     "हमारी टीम ट्रांजेक्शन वेरिफाई करके अपडेट करेगी। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                 )
#             else:
#                 reply = (
#                     "I understand your concern. I have logged a priority payment-support case linked to your registered mobile number. "
#                     "Our finance team will verify the transaction and update you shortly. Is there anything else I can help you with?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="payment_issue", resolution="Payment Support Ticket Logged", ticket_ref="TKT-PAY-409")
#             return reply
#
#         # 9. ACCOUNT SUPPORT (Password / Login / Email)
#         if any(w in lower for w in [
#             "forgot my password", "can't login", "cannot login", "change my email",
#             "पासवर्ड भूल", "लॉगिन नहीं हो रहा"
#         ]):
#             self.intent = "account_support"
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = (
#                     "आप HealthMug ऐप या वेबसाइट के लॉगिन पेज पर 'Forgot Password' चुनकर अपने रजिस्टर्ड मोबाइल या ईमेल से खाता रीसेट कर सकते हैं। "
#                     "ध्यान रखें, कभी भी अपना पासवर्ड किसी के साथ शेयर न करें। क्या मैं कोई और मदद कर सकती हूँ?"
#                 )
#             else:
#                 reply = (
#                     "You can reset your account access by selecting 'Forgot Password' on the HealthMug login page using your registered mobile number or email. "
#                     "Please remember never to share your password on a call. Is there anything else I can assist you with?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="account_support", resolution="Account Recovery Guided")
#             return reply
#
#         # =================================================
#         # MULTI-TURN STATE HANDLERS (Based on self.awaiting)
#         # =================================================
#
#         # A. Awaiting Order ID for active intent
#         if self.awaiting in ("order_id", "other_order_id", "transfer_order_id") or extracted_oid:
#             oid = extracted_oid
#             norm_digits = re.sub(r"\D", "", customer_text.translate(HINDI_DIGITS_MAP))
#             if not oid and self.awaiting != "other_order_id" and (
#                 any(w in lower for w in ["don't know", "dont have", "forgot", "remember", "number", "email", "@", "नहीं पता", "याद नहीं", "नंबर से"])
#                 or len(norm_digits) >= 9
#             ):
#                 oid = self.order_id  # Resolve via customer's registered mobile number / email
#             elif not oid and 3 <= len(norm_digits) <= 8:
#                 oid = f"HM{norm_digits}"
#
#             if oid:
#                 self.collected_order_id = oid
#                 if self.awaiting == "transfer_order_id" or self.intent == "human_transfer":
#                     return self._complete_human_transfer(oid)
#                 if self.intent == "return_replacement":
#                     self.awaiting = "damaged_product_name"
#                     reply = (
#                         "धन्यवाद। आपके ऑर्डर में कौन सा प्रोडक्ट डैमेज या खराब हुआ है?"
#                         if self.current_language == "hi" else
#                         "Thank you. Which product in the order is damaged?"
#                     )
#                     self.messages.append({"role": "assistant", "content": reply})
#                     self._save_db(order_id=oid)
#                     return reply
#                 if self.intent == "refund_status":
#                     return self._respond_refund_status(oid)
#                 if self.intent == "cancellation":
#                     return self._respond_cancellation_check(oid)
#                 if self.intent == "delivery_delay":
#                     return self._respond_delivery_delay(oid)
#                 # Default to order status tracking (validates customer ownership!)
#                 return self._respond_order_status(oid)
#             elif self.awaiting in ("order_id", "other_order_id"):
#                 # Customer spoke while we were waiting for an order ID, but no digits were detected
#                 reply = (
#                     "कृपया अपना ऑर्डर आईडी बताइए, जैसे HM और उसके बाद के अंक।"
#                     if self.current_language == "hi" else
#                     "Please tell me your order ID, starting with HM followed by the numbers."
#                 )
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         # B. Demo 1 Follow-up: "Can you tell me where it is?" / "Where has it reached?"
#         if any(w in lower for w in [
#             "where it is", "where is it", "where has it reached", "tracking update", "current location",
#             "कहाँ पहुँचा", "कहाँ पर है", "अभी कहाँ है", "kaha pahucha", "kahan hai", "kahan par hai"
#         ]):
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = "जी, लेटेस्ट ट्रैकिंग अपडेट के अनुसार यह लोकल डिलीवरी सेंटर पर पहुँच चुका है।"
#             else:
#                 reply = "Yes. The latest tracking update shows that it has reached the local delivery facility."
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="in_transit", resolution="Local Delivery Facility Reached")
#             return reply
#
#         # C. Demo 2 Turn 3: Customer names the damaged product ("ABC Syrup")
#         if self.awaiting == "damaged_product_name":
#             prod_name = customer_text.strip().rstrip(".।!")
#             if "abc" in lower or "syrup" in lower or "सिरप" in customer_text:
#                 prod_name = "ABC Syrup"
#             self.collected_product = prod_name
#             self.awaiting = "replacement_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"समझ गई। चूंकि {prod_name} डैमेज मिला है, हम इसे डैमेज्ड-प्रोडक्ट इश्यू के रूप में दर्ज कर रहे हैं। "
#                     f"वेरिफिकेशन के लिए आपको प्रोडक्ट और पार्सल पैकेजिंग की फोटो भी देनी पड़ सकती है।"
#                 )
#             else:
#                 reply = (
#                     "Understood. Since the product was received damaged, we'll need this recorded as a damaged-product issue. "
#                     "You may also be asked to provide photographs of the product and parcel packaging for verification."
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="damaged_reported", resolution=f"Damaged Issue: {prod_name}")
#             return reply
#
#         # D. Demo 2 Turn 4: Customer asks for another bottle / replacement ("I want another bottle")
#         if self.awaiting == "replacement_confirm" or any(w in lower for w in [
#             "another bottle", "want a replacement", "replace it", "send another",
#             "दूसरी बोतल", "रिप्लेसमेंट चाहिए", "बदलना है", "दूसरा भेज"
#         ]):
#             prod = self.collected_product or "ABC Syrup"
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = f"मैंने {prod} के लिए आपका रिप्लेसमेंट रिक्वेस्ट दर्ज कर लिया है। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#             else:
#                 reply = f"I've recorded your request as a replacement request for {prod}. Is there anything else I can help you with?"
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(
#                 status="replacement_requested",
#                 resolution=f"Replacement Logged ({prod})",
#                 ticket_ref=f"TKT-REP-{self.collected_order_id or self.order_id}"
#             )
#             return reply
#
#         # E. Demo 4 Turn 3: Customer asks "When will I receive it?" regarding refund
#         if self.awaiting == "refund_timing_followup" or (
#             self.intent == "refund_status" and any(w in lower for w in ["when will", "how many days", "how long", "कब तक", "कितने दिन", "kab tak"])
#         ):
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = (
#                     "बैंक प्रोसेसिंग का समय अलग-अलग हो सकता है, इसलिए मैं आपको कोई गलत तारीख नहीं देना चाहती। "
#                     "यदि तय समय से अधिक देरी होती है, तो मैं आपके केस को सपोर्ट टीम को एस्केलेट कर सकती हूँ।"
#                 )
#             else:
#                 reply = (
#                     "Bank processing times can vary, so I don't want to give you an incorrect date. "
#                     "If you'd like, I can escalate the case if the refund remains pending beyond the expected processing period."
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="refund_initiated", resolution="Refund Processing Explained")
#             return reply
#
#         # F. Intent 3 Cancellation Confirmation
#         if self.awaiting == "cancel_confirm":
#             oid = self.collected_order_id or "HM12345"
#             if is_affirmative(customer_text):
#                 self.awaiting = "anything_else"
#                 if self.current_language == "hi":
#                     reply = f"आपका ऑर्डर {oid} सफलतापूर्वक कैंसिल कर दिया गया है। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                 else:
#                     reply = f"Your cancellation request for order {oid} has been processed. Is there anything else I can help you with?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db(status="cancelled", resolution=f"Order {oid} Cancelled", ticket_ref=f"CNL-{oid}")
#                 return reply
#             else:
#                 self.awaiting = "anything_else"
#                 if self.current_language == "hi":
#                     reply = f"ठीक है, हमने आपका ऑर्डर {oid} कैंसिल नहीं किया है। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#                 else:
#                     reply = f"Alright, I have kept your order {oid} active. Is there anything else I can help you with?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         # G. Doctor Consultation Category Follow-up
#         if self.awaiting == "consultation_details":
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = (
#                     "धन्यवाद। मैंने आपके डॉक्टर कंसल्टेशन का अनुरोध दर्ज कर लिया है। "
#                     "हमारे हेल्थकेयर कोऑर्डिनेटर जल्द ही आपको कॉल करके अपॉइंटमेंट कन्फर्म करेंगे। क्या मैं कोई और मदद कर सकती हूँ?"
#                 )
#             else:
#                 reply = (
#                     "Thank you. I have registered your consultation request. "
#                     "Our healthcare coordinator will connect you with the doctor shortly. Is there anything else I can assist you with?"
#                 )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="consultation_booked", resolution=f"Doctor Consultation ({customer_text.strip()[:30]})", ticket_ref="DOC-HM-302")
#             return reply
#
#         # I. Handle short filler interruptions ("But", "Um", "Uh")
#         if lower in ("but", "um", "uh", "so", "and", "actually", "listen", "पर", "लेकिन"):
#             reply = (
#                 "जी, कृपया अपनी बात पूरी कीजिए, मैं सुन रही हूँ।"
#                 if self.current_language == "hi" else
#                 "Please go ahead, I'm listening."
#             )
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db()
#             return reply
#
#         # J. Customer responds after receiving tracking, resolution, or follow-up question
#         last_ai_msg = ""
#         for m in reversed(self.messages[:-1]):
#             if m.get("role") == "assistant":
#                 last_ai_msg = (m.get("content") or "").lower()
#                 break
#
#         # If previous AI turn offered a priority follow-up or escalation and customer says "Yeah, please"
#         if any(p in last_ai_msg for p in ["priority follow-up", "escalate", "courier team", "एस्केलेट"]) and is_affirmative(customer_text) and len(cleaned.split()) <= 5:
#             self.awaiting = "closing_confirm"
#             if self.current_language == "hi":
#                 reply = "मैंने आपकी ऑर्डर डिलीवरी के लिए कूरियर और सपोर्ट टीम के पास प्रायोरिटी फॉलो-अप टिकट दर्ज कर दिया है। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#             else:
#                 reply = "I've registered a priority follow-up ticket with our courier team for your order. Is there anything else I can help you with regarding your order?"
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="followup_logged", resolution="Priority Courier Follow-up Logged")
#             return reply
#
#         if self.awaiting in ("anything_else", "tracking_followup"):
#             if is_negative_or_done(customer_text):
#                 self.state = "closed"
#                 if self.current_language == "hi":
#                     reply = "HealthMug में कॉल करने के लिए धन्यवाद। आपका दिन शुभ और स्वस्थ रहे! [CALL_END]"
#                 else:
#                     reply = "Thank you for calling HealthMug. Have a healthy and wonderful day! [CALL_END]"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#             # Demo 1 Turn 4: Customer simply says "Okay" / "Alright" after tracking update
#             if len(cleaned.split()) <= 3 and any(w in lower for w in ["ok", "okay", "alright", "fine", "got it", "theek", "thik", "ठीक", "ओके"]):
#                 self.awaiting = "closing_confirm"
#                 if self.current_language == "hi":
#                     reply = "क्या मैं आपके ऑर्डर से जुड़ी किसी और चीज़ में आपकी मदद कर सकती हूँ?"
#                 else:
#                     reply = "Is there anything else I can help you with regarding your order?"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#             # Customer says "Yes" to "Is there anything else I can help you with?"
#             if len(cleaned.split()) <= 4 and is_affirmative(customer_text):
#                 self.awaiting = None
#                 if self.current_language == "hi":
#                     reply = "जी बिल्कुल, कृपया बताइए मैं आपकी और क्या मदद कर सकती हूँ?"
#                 else:
#                     reply = "Sure, please go ahead and tell me how I can help you."
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         if self.awaiting == "closing_confirm":
#             # ONLY close the call if the customer says No / Nothing else / Thank you
#             if is_negative_or_done(customer_text):
#                 self.state = "closed"
#                 if self.current_language == "hi":
#                     reply = "HealthMug में कॉल करने के लिए धन्यवाद। आपका दिन शुभ और स्वस्थ रहे! [CALL_END]"
#                 else:
#                     reply = "Thank you for calling HealthMug. Have a healthy and wonderful day! [CALL_END]"
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#             # If customer says "Yes" / "Yeah" without details yet, ask how to help instead of hanging up!
#             if len(cleaned.split()) <= 4 and is_affirmative(customer_text):
#                 self.awaiting = None
#                 if self.current_language == "hi":
#                     reply = "जी बिल्कुल, कृपया बताइए मैं आपकी और क्या मदद कर सकती हूँ?"
#                 else:
#                     reply = "Sure, please tell me what else I can help you with."
#                 self.messages.append({"role": "assistant", "content": reply})
#                 self._save_db()
#                 return reply
#
#         # =================================================
#         # LAYER 2: DEEPSEEK LLM FALLBACK (For free-form queries)
#         # =================================================
#         llm_reply = self._query_healthmug_llm(customer_text)
#         if llm_reply:
#             self.messages.append({"role": "assistant", "content": llm_reply})
#             self._save_db()
#             return llm_reply
#
#         # Safe fallback after unrecognized input
#         self.unrecognized_count += 1
#         if self.unrecognized_count >= 2:
#             self.awaiting = "transfer_order_id"
#             if self.current_language == "hi":
#                 reply = "मैं आपको सही जानकारी देना चाहती हूँ। मैं आपकी कॉल हमारी सपोर्ट टीम को ट्रांसफर कर देती हूँ। कृपया अपना ऑर्डर आईडी बताइए।"
#             else:
#                 reply = "I don't have enough verified information to answer that correctly. I can connect you with our support team. May I have your order ID?"
#         else:
#             if self.current_language == "hi":
#                 reply = "मैं आपके ऑर्डर स्टेटस, डिलीवरी, रिटर्न, रिफंड या दवा की उपलब्धता चेक करने में मदद कर सकती हूँ। कृपया बताइए मैं आपकी कैसे सहायता करूँ?"
#             else:
#                 reply = "I can help you with order tracking, delivery issues, returns, refunds, or checking product availability. How may I assist you?"
#
#         self.messages.append({"role": "assistant", "content": reply})
#         self._save_db()
#         return reply
#
#     # =====================================================
#     # INTENT RESPONSE HELPERS
#     # =====================================================
#
#     def _respond_order_status(self, oid: str) -> str:
#         # Verify that this order exists AND belongs to the calling customer (Bug 2)
#         if not self._is_customer_own_order(oid):
#             self.awaiting = "no_order_support_confirm"
#             if self.current_language == "hi":
#                 reply = "माफ़ कीजिए, हमारे पास इस आईडी से आपका कोई ऑर्डर नहीं है। क्या आप हमारी सपोर्ट टीम से बात करना चाहेंगे?"
#             else:
#                 reply = "Sorry, we don't have any order with that ID. Would you like to talk with our support team?"
#             self.messages.append({"role": "assistant", "content": reply})
#             self._save_db(status="unmatched_order", resolution=f"Order {oid} Not Found for Customer")
#             return reply
#
#         order = HEALTHMUG_ORDERS.get(oid.upper(), HEALTHMUG_ORDERS["HM78453"])
#         self.awaiting = "tracking_followup"
#         if order["status"] == "processing":
#             reply = (
#                 f"आपका ऑर्डर {oid} अभी प्रोसेस किया जा रहा है और अभी शिप नहीं हुआ है।"
#                 if self.current_language == "hi" else
#                 f"Your order {oid} is currently being processed and has not been shipped yet."
#             )
#             self._save_db(status="processing", resolution=f"Order {oid}: Processing", order_id=oid)
#         elif order["status"] == "delivered":
#             reply = (
#                 f"हमारे सिस्टम के अनुसार, आपका ऑर्डर {oid} पहले ही डिलीवर हो चुका है।"
#                 if self.current_language == "hi" else
#                 f"According to our system, order {oid} has already been marked as delivered."
#             )
#             self._save_db(status="delivered", resolution=f"Order {oid}: Delivered", order_id=oid)
#         else:
#             eta_en = order.get("expected_delivery_en", "6 November")
#             eta_hi = order.get("expected_delivery_hi", "6 नवंबर")
#             reply = (
#                 f"आपका ऑर्डर {oid} शिप हो चुका है और अभी रास्ते में है। इसकी संभावित डिलीवरी तारीख {eta_hi} है।"
#                 if self.current_language == "hi" else
#                 f"Your order has been shipped and is currently in transit. The expected delivery date is {eta_en}."
#             )
#             self._save_db(
#                 status="in_transit",
#                 resolution=f"In Transit (ETA: {eta_en})",
#                 ticket_ref=f"TRK-{oid}",
#                 order_id=oid
#             )
#         self.messages.append({"role": "assistant", "content": reply})
#         return reply
#
#     def _respond_delivery_delay(self, oid: str) -> str:
#         self.awaiting = "anything_else"
#         if self.current_language == "hi":
#             reply = (
#                 f"मैं देख पा रही हूँ कि आपका ऑर्डर {oid} अभी भी रास्ते में है और संभावित डिलीवरी तारीख निकल चुकी है। "
#                 f"मैंने आपकी डिलीवरी-डिले शिकायत रजिस्टर कर दी है। हमारी सपोर्ट टीम शिपमेंट की जांच करेगी।"
#             )
#         else:
#             reply = (
#                 f"I can see that your order {oid} is still in transit and the expected delivery date has passed. "
#                 f"I've registered your delivery issue. Our support team will review the shipment details."
#             )
#         self.messages.append({"role": "assistant", "content": reply})
#         self._save_db(
#             status="delay_escalated",
#             resolution=f"Delivery Delay Ticket Logged ({oid})",
#             ticket_ref=f"DLY-{oid}",
#             order_id=oid
#         )
#         return reply
#
#     def _respond_cancellation_check(self, oid: str) -> str:
#         order = HEALTHMUG_ORDERS.get(oid)
#         # If order is HM12345 or explicitly processing, allow cancellation with confirmation
#         if (order and order["status"] == "processing") or "12345" in oid:
#             self.awaiting = "cancel_confirm"
#             if self.current_language == "hi":
#                 reply = f"आपका ऑर्डर {oid} अभी शिप नहीं हुआ है। मैं कैंसिलेशन रिक्वेस्ट सबमिट कर सकती हूँ। क्या मैं आपका ऑर्डर कैंसिल कर दूँ?"
#             else:
#                 reply = f"Your order {oid} has not been shipped yet. I can submit a cancellation request. Would you like me to proceed with the cancellation?"
#         else:
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = (
#                     f"आपका ऑर्डर {oid} पहले ही शिप हो चुका है, इसलिए इसे सीधे कैंसिल नहीं किया जा सकता। "
#                     f"आप डिलीवरी के समय पार्सल लेने से मना कर सकते हैं, और पार्सल वापस आने पर आपका रिफंड प्रोसेस शुरू हो जाएगा।"
#                 )
#             else:
#                 reply = (
#                     f"Your order {oid} has already been shipped, so it can no longer be cancelled directly. "
#                     f"You may refuse delivery when the courier arrives, after which the refund process can begin once the returned shipment is received."
#                 )
#         self.messages.append({"role": "assistant", "content": reply})
#         self._save_db(order_id=oid)
#         return reply
#
#     def _respond_refund_status(self, oid: str) -> str:
#         self.awaiting = "refund_timing_followup"
#         if self.current_language == "hi":
#             reply = (
#                 "मैं देख पा रही हूँ कि आपका रिटर्न किया गया प्रोडक्ट मिल चुका है और आपका रिफंड शुरू कर दिया गया है। "
#                 "सिस्टम के अनुसार यह 2 नवंबर को इनिशिएट किया गया था।"
#             )
#         else:
#             reply = (
#                 "I can see that the returned product has been received and your refund has been initiated. "
#                 "The system shows that it was initiated on 2 November."
#             )
#         self.messages.append({"role": "assistant", "content": reply})
#         self._save_db(
#             status="refund_initiated",
#             resolution=f"Refund Initiated (2 Nov)",
#             ticket_ref=f"RFD-{oid}",
#             order_id=oid
#         )
#         return reply
#
#     def _respond_product_availability(self, customer_text: str, lower: str) -> str:
#         # Check if this is specifically Demo 3 Turn 3 (Telmisartan prescription inquiry)
#         if self.awaiting == "prescription_medicine_name" and ("telmisartan" in lower or "टेलमीसार्टन" in customer_text or "40" in lower):
#             matched = HEALTHMUG_PRODUCTS["telmisartan"]
#             self.collected_product = matched["name"]
#             self.matched_catalog_items = [{"name": matched["name"], "price": matched["price"], "mrp": matched["price"]}]
#             self.is_specific_product = True
#             self.awaiting = "purchase_confirm"
#             if self.current_language == "hi":
#                 reply = (
#                     f"जी हाँ, {matched['name']} उपलब्ध है। "
#                     f"{matched['pack_hi']} की कीमत ₹{matched['price']} है। क्या आप इसे खरीदना चाहेंगे?"
#                 )
#             else:
#                 reply = (
#                     f"Yes, {matched['name']} is available in {matched['pack']} at ₹{matched['price']}. "
#                     f"Would you like to purchase it?"
#                 )
#             self._save_db(status="product_checked", resolution=f"Available: {matched['name']} (₹{matched['price']})")
#             self.messages.append({"role": "assistant", "content": reply})
#             return reply
#
#         # Extract optional price budget filters (e.g. "under 500", "between 100 and 500") before extracting product query
#         max_budget = None
#         min_budget = None
#         m_between = re.search(r"\b(?:between|from)\s+(\d{2,5})\s+(?:and|to)\s+(\d{2,5})\b", lower)
#         m_under = re.search(r"\b(?:under|below|less\s+than|within|around)\s+(?:rs\.?\s*|₹\s*)?(\d{2,5})\b", lower)
#         if m_between:
#             min_budget, max_budget = int(m_between.group(1)), int(m_between.group(2))
#         elif m_under:
#             max_budget = int(m_under.group(1))
#
#         # Strip budget numbers from text before extracting product query
#         query_source = re.sub(r"\b(?:between|from)\s+\d{2,5}\s+(?:and|to)\s+\d{2,5}\b", " ", customer_text, flags=re.I)
#         query_source = re.sub(r"\b(?:under|below|less\s+than|within|around|in\s+range\s+of)\s+(?:rs\.?\s*|₹\s*)?\d{2,5}\b", " ", query_source, flags=re.I)
#
#         prod_query = extract_product_query(query_source)
#         found, display_name, items, is_specific = search_healthmug_catalog(prod_query)
#         spoken_prod = display_name or prod_query
#
#         if found and items:
#             # Apply budget filter if customer asked for a specific price range
#             if min_budget is not None or max_budget is not None:
#                 filtered = [
#                     p for p in items
#                     if p.get("price") is not None
#                     and (min_budget is None or p["price"] >= min_budget)
#                     and (max_budget is None or p["price"] <= max_budget)
#                 ]
#                 if filtered:
#                     items = filtered
#                 else:
#                     all_prices = [p["price"] for p in items if p.get("price")]
#                     min_all = min(all_prices) if all_prices else 0
#                     self.awaiting = "purchase_confirm"
#                     self.matched_catalog_items = items
#                     self.collected_product = spoken_prod
#                     self.is_specific_product = is_specific
#                     reply = (
#                         f"We don't have {spoken_prod} in that exact budget, but options start from ₹{min_all} on HealthMug. Would you like to purchase it?"
#                     )
#                     self.messages.append({"role": "assistant", "content": reply})
#                     self._save_db(status="product_checked", resolution=f"Available from ₹{min_all}: {spoken_prod[:25]}")
#                     return reply
#
#             self.matched_catalog_items = items
#             self.awaiting = "purchase_confirm"
#             wants_range = any(w in lower for w in ["range", "price range", "starting", "options"])
#             priced_items = [p for p in items if p.get("price")]
#
#             if is_specific and not wants_range:
#                 top = priced_items[0] if priced_items else items[0]
#                 top_name = top["name"]
#                 top_price = top.get("price")
#                 self.collected_product = top_name
#                 self.is_specific_product = True
#                 if self.current_language == "hi":
#                     price_str_hi = f" ₹{top_price} में" if top_price else ""
#                     reply = f"जी हाँ, {top_name}{price_str_hi} उपलब्ध है। क्या आप इसे खरीदना चाहेंगे?"
#                 else:
#                     price_str_en = f" at ₹{top_price}" if top_price else ""
#                     reply = f"Yes, {top_name} is available{price_str_en}. Would you like to purchase it?"
#                 self._save_db(status="product_checked", resolution=f"Available: {top_name[:28]} (₹{top_price})")
#             else:
#                 self.collected_product = spoken_prod
#                 self.is_specific_product = False
#                 prices = [p["price"] for p in priced_items]
#                 if prices:
#                     min_p, max_p = min(prices), max(prices)
#                     if min_p < max_p:
#                         if self.current_language == "hi":
#                             reply = f"जी हाँ, {spoken_prod} ₹{min_p} से ₹{max_p} की प्राइस रेंज में उपलब्ध है। क्या आप इसे खरीदना चाहेंगे?"
#                         else:
#                             reply = f"Yes, {spoken_prod} is available in the price range of ₹{min_p} to ₹{max_p}. Would you like to purchase it?"
#                         self._save_db(status="product_checked", resolution=f"Available: {spoken_prod[:22]} (₹{min_p}-₹{max_p})")
#                     else:
#                         if self.current_language == "hi":
#                             reply = f"जी हाँ, {spoken_prod} ₹{min_p} में उपलब्ध है। क्या आप इसे खरीदना चाहेंगे?"
#                         else:
#                             reply = f"Yes, {spoken_prod} is available at ₹{min_p}. Would you like to purchase it?"
#                         self._save_db(status="product_checked", resolution=f"Available: {spoken_prod[:25]} (₹{min_p})")
#                 else:
#                     if self.current_language == "hi":
#                         reply = f"जी हाँ, {spoken_prod} उपलब्ध है। क्या आप इसे खरीदना चाहेंगे?"
#                     else:
#                         reply = f"Yes, {spoken_prod} is available. Would you like to purchase it?"
#                     self._save_db(status="product_checked", resolution=f"Available: {spoken_prod[:35]}")
#         else:
#             self.awaiting = "anything_else"
#             if self.current_language == "hi":
#                 reply = f"माफ़ कीजिए, हमारे पास अभी {spoken_prod} उपलब्ध नहीं है। क्या मैं आपकी कोई और मदद कर सकती हूँ?"
#             else:
#                 reply = f"Sorry, we don't have any {spoken_prod} available right now. Is there anything else I can help you with?"
#             self._save_db(status="product_unavailable", resolution=f"Unavailable: {spoken_prod[:35]}")
#
#         self.messages.append({"role": "assistant", "content": reply})
#         return reply
#
#     def _handle_human_transfer_request(self, customer_text: str, lower: str, extracted_oid: str | None) -> str:
#         self.intent = "human_transfer"
#         if extracted_oid or self.collected_order_id:
#             return self._complete_human_transfer(extracted_oid or self.collected_order_id)
#
#         self.awaiting = "transfer_order_id"
#         if self.current_language == "hi":
#             reply = (
#                 "जी बिल्कुल, मैं आपकी बात हमारी सपोर्ट टीम से कराती हूँ। "
#                 "कॉल ट्रांसफर करने से पहले, क्या आप अपना ऑर्डर आईडी बता सकते हैं ताकि एजेंट को आपके केस की पूरी जानकारी मिल जाए?"
#             )
#         else:
#             reply = (
#                 "Certainly. I'll connect you with the support team. "
#                 "Before I transfer you, may I have your order ID so the agent receives the details of your case?"
#             )
#         self.messages.append({"role": "assistant", "content": reply})
#         self._save_db(status="escalation_pending", resolution="Awaiting Order ID for Transfer")
#         return reply
#
#     def _complete_human_transfer(self, oid: str) -> str:
#         self.state = "closed"
#         if self.current_language == "hi":
#             reply = (
#                 f"धन्यवाद। मैं आपका ऑर्डर आईडी {oid} और आपके रिटर्न-डिस्प्यूट की जानकारी सपोर्ट एजेंट को भेज रही हूँ "
#                 f"ताकि आपको दोबारा सब कुछ न बताना पड़े।[CALL_END]"
#             )
#         else:
#             reply = (
#                 "Thank you. I'll pass the order ID and your return-dispute information "
#                 "to the support agent so you don't have to explain everything again. [CALL_END]"
#             )
#         self.messages.append({"role": "assistant", "content": reply})
#         self._save_db(
#             status="escalated_to_human",
#             resolution=f"Transferred to Agent (Order {oid})",
#             ticket_ref=f"ESC-{oid}",
#             order_id=oid
#         )
#         return reply
#
#     def _query_healthmug_llm(self, customer_text: str) -> str | None:
#         if not DEEPSEEK_API_KEY:
#             return None
#         try:
#             lang_instruction = (
#                 "Respond ONLY in natural, polite conversational Hindi (Devanagari script). NEVER speak or write in Punjabi (Gurmukhi) under any circumstances."
#                 if self.current_language == "hi" else
#                 "Respond ONLY in clear, polite conversational English. NEVER speak or write in Punjabi (Gurmukhi) under any circumstances."
#             )
#             system_prompt = (
#                 "You are HealthMug's AI Customer Support Voice Assistant. "
#                 "Keep your response short: 1 to 2 concise sentences suitable for a voice phone call. "
#                 "Ask only one question at a time. "
#                 "Never diagnose medical conditions or recommend prescription medicines. "
#                 "Never ask for OTP, PIN, CVV, or passwords. "
#                 "Never fabricate order statuses or refund dates. "
#                 "Never claim non-pharmacy or non-medical items (like bicycles, cycles, electronics, clothes, vehicles) are available on HealthMug. HealthMug only sells Homeopathy, Ayurveda, Unani, Nutrition, and Pharmacy wellness products. "
#                 "If the customer asks to schedule a call with customer support, confirm that you have scheduled a callback with the support team and they will reach out soon. "
#                 "Strictly use ONLY English or Hindi. Never use Punjabi or any other regional language. "
#                 f"Customer Name: {self.name}, Product: {self.product_name}, Delivery Address: {self.confirmed_address or self.default_address}, Phone: {self.phone}, Order Status: In Transit, Expected Delivery Date: {self.expected_delivery}. "
#                 f"If the customer asks about delivery date or order status, inform them their order for {self.product_name} is in transit and scheduled for delivery on {self.expected_delivery}. "
#                 "Refer to the customer's product name and delivery address instead of asking for an order ID. "
#                 "If the customer says the address is wrong or wants to change it, politely ask for their new address. "
#                 f"{lang_instruction}"
#             )
#             recent_msgs = [{"role": "system", "content": system_prompt}] + self.messages[-6:]
#             resp = requests.post(
#                 f"{DEEPSEEK_BASE_URL}/chat/completions",
#                 headers={
#                     "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
#                     "Content-Type": "application/json"
#                 },
#                 json={
#                     "model": "deepseek-chat",
#                     "messages": recent_msgs,
#                     "max_tokens": 90,
#                     "temperature": 0.2
#                 },
#                 timeout=2.8
#             )
#             if resp.ok:
#                 content = resp.json()["choices"][0]["message"]["content"].strip()
#                 content = re.sub(r"[\u0A00-\u0A7F]+", "", content).strip()
#                 return re.sub(r"[\*\#]", "", content)
#         except Exception as e:
#             print(f"[HEALTHMUG LLM FALLBACK WARNING] {e}")
#         return None
#
#
# # =========================================================
# # ACTIVE VOICE AGENT ALIAS (CURRENT DEMO: HEALTHMUG)
# # =========================================================
# VoiceAgent = HealthMugAgent
# OrangeFinanceAgent = HealthMugAgent  # Compatibility alias for existing callers


# =========================================================
# SNAPDEAL LEGACY AGENT (PRESERVED & COMMENTED OUT FOR DEMO)
# To re-activate Snapdeal demo in future, uncomment class below:
# =========================================================
"""
class SnapdealVoiceAgent:
    def __init__(
        self,
        name: str = "Customer",
        phone: str = "",
        product_name: str = "LEWEL Grey Oversized T-Shirt",
        default_address: str = "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309",
        lead_id: int | None = None
    ):
        self.name = name or "Customer"
        self.phone = phone or ""
        self.product_name = product_name or "LEWEL Grey Oversized T-Shirt"
        self.default_address = default_address or "Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309"
        self.lead_id = lead_id
        self.state = "interest_check"
        self.current_language = "en"
        self.messages = []
"""
