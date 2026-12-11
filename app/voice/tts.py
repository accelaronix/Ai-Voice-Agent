import base64
import hashlib
import io
import os
import re
import wave
import numpy as np
from scipy.signal import resample_poly

from dotenv import load_dotenv
from sarvamai import SarvamAI
from sarvamai.play import save


load_dotenv()


SARVAM_API_KEY = os.getenv(
    "SARVAM_API_KEY"
)


if not SARVAM_API_KEY:
    raise RuntimeError(
        "SARVAM_API_KEY is missing from .env"
    )


client = SarvamAI(
    api_subscription_key=SARVAM_API_KEY
)


def detect_language_code(text: str) -> str:
    # Tamil script (\u0B80-\u0BFF)
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta-IN"
    # Malayalam script (\u0D00-\u0D7F)
    if re.search(r"[\u0D00-\u0D7F]", text):
        return "ml-IN"
    # Telugu script (\u0C00-\u0C7F)
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te-IN"
    # Devanagari script (Hindi / Hinglish)
    if re.search(r"[\u0900-\u097F]", text):
        return "hi-IN"
    # English / Latin script (Punjabi pa-IN is strictly disabled)
    return "en-IN"


def clean_text_for_tts(text: str, language_code: str | None = None) -> str:
    """
    Normalizes symbols, currency, percentages, and dashes before sending to TTS.
    Raw symbols (₹, %, commas inside numbers) cause Sarvam's internal text normalizer
    to insert awkward acoustic pauses and drop pitch/speed, especially in English.
    """
    if not text:
        return text

    target_lang = language_code or detect_language_code(text)
    t = text

    if target_lang == "en-IN":
        # ₹4,850 or ₹ 4850 -> 4850 rupees
        t = re.sub(r"₹\s*(\d[\d,]*\b)", lambda m: m.group(1).replace(",", "") + " rupees", t)
        # Rs. 4,850 or Rs 4850 -> 4850 rupees
        t = re.sub(r"Rs\.?\s*(\d[\d,]*\b)", lambda m: m.group(1).replace(",", "") + " rupees", t)
        # 36% -> 36 percent
        t = re.sub(r"(\d+)\s*%", r"\1 percent", t)
        # Remove commas inside numbers (e.g., 4,850 -> 4850)
        t = re.sub(r"(\d+),(\d+)", r"\1\2", t)
        # Replace em-dashes and en-dashes with comma for smooth prosody
        t = t.replace("—", ", ").replace("–", ", ")
    elif target_lang == "ta-IN":
        # ₹4,850 -> 4850 ரூபாய்
        t = re.sub(r"₹\s*(\d[\d,]*\b)", lambda m: m.group(1).replace(",", "") + " ரூபாய்", t)
        t = re.sub(r"(\d+)\s*%", r"\1 சதவீதம்", t)
        t = re.sub(r"(\d+),(\d+)", r"\1\2", t)
        t = t.replace("—", ", ").replace("–", ", ")
    elif target_lang == "ml-IN":
        # ₹4,850 -> 4850 രൂപ
        t = re.sub(r"₹\s*(\d[\d,]*\b)", lambda m: m.group(1).replace(",", "") + " രൂപ", t)
        t = re.sub(r"(\d+)\s*%", r"\1 ശതമാനം", t)
        t = re.sub(r"(\d+),(\d+)", r"\1\2", t)
        t = t.replace("—", ", ").replace("–", ", ")
    elif target_lang == "hi-IN":
        # ₹4,850 -> 4850 रुपये
        t = re.sub(r"₹\s*(\d[\d,]*\b)", lambda m: m.group(1).replace(",", "") + " रुपये", t)
        t = re.sub(r"(\d+)\s*%", r"\1 प्रतिशत", t)
        t = re.sub(r"(\d+),(\d+)", r"\1\2", t)
        t = t.replace("—", ", ").replace("–", ", ")
    elif target_lang == "te-IN":
        t = re.sub(r"₹\s*(\d[\d,]*\b)", lambda m: m.group(1).replace(",", "") + " రూపాయలు", t)
        t = re.sub(r"(\d+)\s*%", r"\1 శాతం", t)
        t = re.sub(r"(\d+),(\d+)", r"\1\2", t)
        t = t.replace("—", ", ").replace("–", ", ")

    # Clean multiple spaces
    t = re.sub(r"\s+", " ", t).strip()
    return t


TTS_MODEL = "bulbul:v3"
TTS_SPEAKER = "shubh"


# =========================================================
# IN-MEMORY PCM AUDIO CACHE (0.00s GREETING & COMMON PHRASES)
# =========================================================

_PCM_CACHE: dict[tuple[str, int], bytes] = {}

PRELOAD_MAP_16K = {
    # Snapdeal Core Flow (16 kHz HD Voice)
    "नमस्ते Priyanshu, मैं Snapdeal की तरफ से बात कर रहा हूँ। क्या अभी 1 मिनट बात हो सकती है?": "audio_cache/greeting_snapdeal_priyanshu_16k.pcm",
    "नमस्ते शुभम, मैं Snapdeal की तरफ से बात कर रहा हूँ। क्या अभी 1 मिनट बात हो सकती है?": "audio_cache/greeting_snapdeal_shubham_16k.pcm",
    "नमस्ते, मैं Snapdeal की तरफ से बात कर रहा हूँ। क्या अभी 1 मिनट बात हो सकती है?": "audio_cache/greeting_snapdeal_default_16k.pcm",
    "हम हिंदी, English, और Hinglish में बात कर सकते हैं। आप किस भाषा में बात करना पसंद करेंगे?": "audio_cache/ask_language_3lang_16k.pcm",
    "बहुत बढ़िया! हमने देखा कि आपके Snapdeal कार्ट में कुछ सामान पेंडिंग है। क्या आप हाल ही में कोई शॉपिंग देख रहे थे, या चेकआउट में कोई परेशानी आई थी?": "audio_cache/snapdeal_q3_hi_16k.pcm",
    "Great! We noticed that you have items saved in your Snapdeal cart. Were you shopping for casual wear recently, or did you face any issue during checkout?": "audio_cache/snapdeal_q3_en_16k.pcm",
    "समझ गया! आपके कार्ट में LEWEL की Grey Oversized T-Shirt (Large size) और 32 साइज की Denim Jeans सेव हैं। आज Snapdeal आपको इस पर 15% का additional discount offer कर रहा है। क्या आप इसे अभी खरीदना चाहेंगे?": "audio_cache/snapdeal_q4_hi_16k.pcm",
    "Understood! In your Snapdeal cart, you have the LEWEL Grey Oversized T-Shirt in Large size and Denim Jeans in size 32. Today we're offering an additional 15% discount on them. Would you like to purchase it?": "audio_cache/snapdeal_q4_en_16k.pcm",
    "बहुत बढ़िया! आपका 15% डिस्काउंट कूपन कोड आपके मोबाइल नंबर पर भेज दिया गया है, या आप इसे Snapdeal ऐप से भी क्लेम कर सकते हैं। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_buy_yes_hi_16k.pcm",
    "Great! Your 15% discount coupon code has been sent to your mobile number, or you can claim it directly from the Snapdeal app. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_buy_yes_en_16k.pcm",
    "कोई बात नहीं! क्या हम ये product आपके कार्ट से हटा दें?": "audio_cache/snapdeal_remove_q_hi_16k.pcm",
    "No problem! Should we remove this product from your cart?": "audio_cache/snapdeal_remove_q_en_16k.pcm",
    "कोई बात नहीं! 15 दिनों में यह अपने आप हट जाएगा या आप इसे Snapdeal ऐप से तुरंत हटा सकते हैं। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_auto_remove_hi_16k.pcm",
    "No problem! In 15 days it will automatically get removed or you can remove it instantly from Snapdeal app. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_auto_remove_en_16k.pcm",
    "कोई बात नहीं! 15 दिनों में यह अपने आप हट जाएगा या आप इसे Snapdeal ऐप से तुरंत हटा सकते हैं।": "audio_cache/snapdeal_auto_remove_short_hi_16k.pcm",
    "No problem! In 15 days it will automatically get removed or you can remove it instantly from Snapdeal app.": "audio_cache/snapdeal_auto_remove_short_en_16k.pcm",
    "ठीक है, हमने इसे आपके कार्ट से हटा दिया है। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_remove_yes_hi_16k.pcm",
    "Alright, we have removed it from your cart. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_remove_yes_en_16k.pcm",
    "ठीक है, यह आपके कार्ट में सेव रहेगा ताकि आप बाद में खरीद सकें। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_remove_no_hi_16k.pcm",
    "Alright, it will remain saved in your cart for later. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_remove_no_en_16k.pcm",
    # Snapdeal COD & Address Flow (16 kHz)
    "Should I order it cash on delivery for you?": "audio_cache/snapdeal_cod_en_16k.pcm",
    "क्या मैं इसे आपके लिए Cash on Delivery पर ऑर्डर कर दूँ?": "audio_cache/snapdeal_cod_hi_16k.pcm",
    "Could you please confirm your phone number?": "audio_cache/snapdeal_phone_en_16k.pcm",
    "क्या आप अपना फोन नंबर कन्फर्म कर सकते हैं?": "audio_cache/snapdeal_phone_hi_16k.pcm",
    "Please tell me your delivery address.": "audio_cache/snapdeal_addr_ask_en_16k.pcm",
    "कृपया अपना नया डिलीवरी पता बताइए।": "audio_cache/snapdeal_addr_ask_hi_16k.pcm",
    "कोई बात नहीं, कृपया अपना पूरा पता पिन कोड के साथ बताइए।": "audio_cache/snapdeal_addr_pincode_ask_hi_16k.pcm",
    "No problem, please tell me your full address with pin code.": "audio_cache/snapdeal_addr_pincode_ask_en_16k.pcm",
    # Snapdeal Suggestions Flow (16 kHz)
    "No problem, should I send you some suggestions?": "audio_cache/snapdeal_suggest_ask_en_16k.pcm",
    "This is a different product. Should I send some suggestions for it?": "audio_cache/snapdeal_suggest_diff_ask_en_16k.pcm",
    "Suggestions have been sent on your WhatsApp. Have a good day!": "audio_cache/snapdeal_suggest_sent_en_16k.pcm",
    "कोई बात नहीं, क्या मैं आपको कुछ suggestions भेज दूँ?": "audio_cache/snapdeal_suggest_ask_hi_16k.pcm",
    "यह एक अलग प्रोडक्ट है। क्या मैं इसके कुछ suggestions आपके WhatsApp पर भेज दूँ?": "audio_cache/snapdeal_suggest_diff_ask_hi_16k.pcm",
    "Suggestions आपके WhatsApp पर भेज दिए गए हैं। आपका दिन शुभ हो!": "audio_cache/snapdeal_suggest_sent_hi_16k.pcm",
    "No problem, have a good day!": "audio_cache/snapdeal_goodbye_en_16k.pcm",
    "कोई बात नहीं, आपका दिन शुभ हो!": "audio_cache/snapdeal_goodbye_short_hi_16k.pcm",
    "कोई बात नहीं! आप Snapdeal ऐप पर कभी भी अपना कार्ट चेक कर सकते हैं। धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_busy_16k.pcm",
    "कोई बात नहीं, Snapdeal को समय देने के लिए धन्यवाद। आपका दिन शुभ हो!": "audio_cache/snapdeal_goodbye_hi_16k.pcm",
    "माफ़ कीजिए, क्या आप एक बार फिर बता सकते हैं?": "audio_cache/fallback_16k.pcm",
    "Pardon me, could you please repeat that?": "audio_cache/fallback_en_16k.pcm",
    # Punjabi preloads (Preserved for future use)
    # "ਬਹੁਤ ਵਧੀਆ! ਅਸੀਂ ਦੇਖਿਆ ਕਿ ਤੁਹਾਡੇ Snapdeal ਕਾਰਟ ਵਿੱਚ ਕੁਝ ਸਮਾਨ ਪੈਂਡਿੰਗ ਹੈ...": "audio_cache/snapdeal_q3_pa_16k.pcm",
}

PRELOAD_MAP_8K = {
    # Snapdeal Core Flow (8 kHz Standard Voice)
    "नमस्ते Priyanshu, मैं Snapdeal की तरफ से बात कर रहा हूँ। क्या अभी 1 मिनट बात हो सकती है?": "audio_cache/greeting_snapdeal_priyanshu_8k.pcm",
    "नमस्ते शुभम, मैं Snapdeal की तरफ से बात कर रहा हूँ। क्या अभी 1 मिनट बात हो सकती है?": "audio_cache/greeting_snapdeal_shubham_8k.pcm",
    "नमस्ते, मैं Snapdeal की तरफ से बात कर रहा हूँ। क्या अभी 1 मिनट बात हो सकती है?": "audio_cache/greeting_snapdeal_default_8k.pcm",
    "हम हिंदी, English, और Hinglish में बात कर सकते हैं। आप किस भाषा में बात करना पसंद करेंगे?": "audio_cache/ask_language_3lang_8k.pcm",
    "बहुत बढ़िया! हमने देखा कि आपके Snapdeal कार्ट में कुछ सामान पेंडिंग है। क्या आप हाल ही में कोई शॉपिंग देख रहे थे, या चेकआउट में कोई परेशानी आई थी?": "audio_cache/snapdeal_q3_hi_8k.pcm",
    "Great! We noticed that you have items saved in your Snapdeal cart. Were you shopping for casual wear recently, or did you face any issue during checkout?": "audio_cache/snapdeal_q3_en_8k.pcm",
    "समझ गया! आपके कार्ट में LEWEL की Grey Oversized T-Shirt (Large size) और 32 साइज की Denim Jeans सेव हैं। आज Snapdeal आपको इस पर 15% का additional discount offer कर रहा है। क्या आप इसे अभी खरीदना चाहेंगे?": "audio_cache/snapdeal_q4_hi_8k.pcm",
    "Understood! In your Snapdeal cart, you have the LEWEL Grey Oversized T-Shirt in Large size and Denim Jeans in size 32. Today we're offering an additional 15% discount on them. Would you like to purchase it?": "audio_cache/snapdeal_q4_en_8k.pcm",
    "बहुत बढ़िया! आपका 15% डिस्काउंट कूपन कोड आपके मोबाइल नंबर पर भेज दिया गया है, या आप इसे Snapdeal ऐप से भी क्लेम कर सकते हैं। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_buy_yes_hi_8k.pcm",
    "Great! Your 15% discount coupon code has been sent to your mobile number, or you can claim it directly from the Snapdeal app. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_buy_yes_en_8k.pcm",
    "कोई बात नहीं! क्या हम ये product आपके कार्ट से हटा दें?": "audio_cache/snapdeal_remove_q_hi_8k.pcm",
    "No problem! Should we remove this product from your cart?": "audio_cache/snapdeal_remove_q_en_8k.pcm",
    "कोई बात नहीं! 15 दिनों में यह अपने आप हट जाएगा या आप इसे Snapdeal ऐप से तुरंत हटा सकते हैं। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_auto_remove_hi_8k.pcm",
    "No problem! In 15 days it will automatically get removed or you can remove it instantly from Snapdeal app. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_auto_remove_en_8k.pcm",
    "कोई बात नहीं! 15 दिनों में यह अपने आप हट जाएगा या आप इसे Snapdeal ऐप से तुरंत हटा सकते हैं।": "audio_cache/snapdeal_auto_remove_short_hi_8k.pcm",
    "No problem! In 15 days it will automatically get removed or you can remove it instantly from Snapdeal app.": "audio_cache/snapdeal_auto_remove_short_en_8k.pcm",
    "ठीक है, हमने इसे आपके कार्ट से हटा दिया है। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_remove_yes_hi_8k.pcm",
    "Alright, we have removed it from your cart. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_remove_yes_en_8k.pcm",
    "ठीक है, यह आपके कार्ट में सेव रहेगा ताकि आप बाद में खरीद सकें। Snapdeal से बात करने के लिए धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_remove_no_hi_8k.pcm",
    "Alright, it will remain saved in your cart for later. Thank you for choosing Snapdeal, have a wonderful day!": "audio_cache/snapdeal_remove_no_en_8k.pcm",
    # Snapdeal COD & Address Flow (8 kHz)
    "Should I order it cash on delivery for you?": "audio_cache/snapdeal_cod_en_8k.pcm",
    "क्या मैं इसे आपके लिए Cash on Delivery पर ऑर्डर कर दूँ?": "audio_cache/snapdeal_cod_hi_8k.pcm",
    "Could you please confirm your phone number?": "audio_cache/snapdeal_phone_en_8k.pcm",
    "क्या आप अपना फोन नंबर कन्फर्म कर सकते हैं?": "audio_cache/snapdeal_phone_hi_8k.pcm",
    "Please tell me your delivery address.": "audio_cache/snapdeal_addr_ask_en_8k.pcm",
    "कृपया अपना नया डिलीवरी पता बताइए।": "audio_cache/snapdeal_addr_ask_hi_8k.pcm",
    "No problem, please tell me your full address with pin code.": "audio_cache/snapdeal_addr_pincode_ask_en_8k.pcm",
    "कोई बात नहीं, कृपया अपना पूरा पता पिन कोड के साथ बताइए।": "audio_cache/snapdeal_addr_pincode_ask_hi_8k.pcm",
    # Snapdeal Suggestions Flow (8 kHz)
    "No problem, should I send you some suggestions?": "audio_cache/snapdeal_suggest_ask_en_8k.pcm",
    "This is a different product. Should I send some suggestions for it?": "audio_cache/snapdeal_suggest_diff_ask_en_8k.pcm",
    "Suggestions have been sent on your WhatsApp. Have a good day!": "audio_cache/snapdeal_suggest_sent_en_8k.pcm",
    "कोई बात नहीं, क्या मैं आपको कुछ suggestions भेज दूँ?": "audio_cache/snapdeal_suggest_ask_hi_8k.pcm",
    "यह एक अलग प्रोडक्ट है। क्या मैं इसके कुछ suggestions आपके WhatsApp पर भेज दूँ?": "audio_cache/snapdeal_suggest_diff_ask_hi_8k.pcm",
    "Suggestions आपके WhatsApp पर भेज दिए गए हैं। आपका दिन शुभ हो!": "audio_cache/snapdeal_suggest_sent_hi_8k.pcm",
    "No problem, have a good day!": "audio_cache/snapdeal_goodbye_en_8k.pcm",
    "कोई बात नहीं, आपका दिन शुभ हो!": "audio_cache/snapdeal_goodbye_short_hi_8k.pcm",
    "कोई बात नहीं! आप Snapdeal ऐप पर कभी भी अपना कार्ट चेक कर सकते हैं। धन्यवाद, आपका दिन शुभ हो!": "audio_cache/snapdeal_busy_8k.pcm",
    "कोई बात नहीं, Snapdeal को समय देने के लिए धन्यवाद। आपका दिन शुभ हो!": "audio_cache/snapdeal_goodbye_hi_8k.pcm",
    "माफ़ कीजिए, क्या आप एक बार फिर बता सकते हैं?": "audio_cache/fallback_8k.pcm",
    "Pardon me, could you please repeat that?": "audio_cache/fallback_en_8k.pcm",
    # Punjabi preloads (Preserved for future use)
    # "ਬਹੁਤ ਵਧੀਆ! ਅਸੀਂ ਦੇਖਿਆ ਕਿ ਤੁਹਾਡੇ Snapdeal ਕਾਰਟ ਵਿੱਚ ਕੁਝ ਸਮਾਨ ਪੈਂਡਿੰਗ ਹੈ...": "audio_cache/snapdeal_q3_pa_8k.pcm",
}

for text_key, pcm_file in PRELOAD_MAP_16K.items():
    if os.path.exists(pcm_file):
        try:
            with open(pcm_file, "rb") as f:
                _PCM_CACHE[(text_key, 16000)] = f.read()
        except Exception as e:
            print(f"Warning: could not preload {pcm_file}: {e}")

for text_key, pcm_file in PRELOAD_MAP_8K.items():
    if os.path.exists(pcm_file):
        try:
            with open(pcm_file, "rb") as f:
                _PCM_CACHE[(text_key, 8000)] = f.read()
        except Exception as e:
            print(f"Warning: could not preload {pcm_file}: {e}")


def get_or_generate_pcm(
    text: str,
    target_sample_rate: int = 16000,
    language_code: str | None = None,
    speaker: str | None = None,
    pace: float | None = None
) -> bytes:
    """
    Returns signed 16-bit mono little-endian PCM audio bytes for the given text.
    If pre-cached, returns instantly (0.00s).
    Otherwise, generates via Sarvam bulbul:v3 natively at target_sample_rate.
    Supports dynamic speaker selection & optimized pacing:
      - 'priya' / 'female' / 'soft': Gentle female voice (pace=1.24 for hi/ml, 1.26 for en)
      - 'kabir' / 'male' / 'hot': Authoritative male voice (pace=1.18 for hi/ml, 1.28 for en)
    """
    clean_text = text.strip()

    # 1. Quick check for preloaded in-memory phrases (e.g. Snapdeal 0.00s preloads)
    legacy_key = (clean_text, target_sample_rate)
    if legacy_key in _PCM_CACHE and (speaker is None or speaker == TTS_SPEAKER) and pace is None:
        return _PCM_CACHE[legacy_key]

    # Map friendly speaker aliases
    effective_speaker = TTS_SPEAKER
    if speaker:
        s_low = str(speaker).lower()
        if s_low in ("female", "soft", "priya", "kavya"):
            effective_speaker = "priya"
        elif s_low in ("male", "hot", "kabir", "shubh"):
            effective_speaker = "kabir"
        else:
            effective_speaker = speaker

    # Detect language if not explicitly provided or invalid
    detected_code = detect_language_code(clean_text)
    if not language_code or language_code != detected_code or language_code not in ("hi-IN", "en-IN", "te-IN", "ml-IN", "ta-IN"):
        language_code = detected_code

    # Apply symbol & number normalization for natural TTS prosody (removes ₹, %, dashes, commas)
    clean_text = clean_text_for_tts(clean_text, language_code)

    # Dynamic pace optimization:
    # Sarvam's English (en-IN) acoustic model speaks slower than Hindi/Malayalam,
    # so we set English pace to 1.28 for kabir and 1.26 for priya to maintain brisk, conversational cadence.
    if pace is not None:
        effective_pace = float(pace)
    elif language_code == "en-IN":
        if effective_speaker == "priya":
            effective_pace = 1.26
        elif effective_speaker == "kabir":
            effective_pace = 1.28
        else:
            effective_pace = 1.25
    elif effective_speaker == "priya":
        effective_pace = 1.24
    elif effective_speaker == "kabir":
        effective_pace = 1.18
    else:
        effective_pace = 1.18

    cache_key = (clean_text, target_sample_rate, effective_speaker, effective_pace)

    if cache_key in _PCM_CACHE:
        return _PCM_CACHE[cache_key]

    # Check persistent disk cache in audio_cache/ so server reloads (--reload) NEVER re-bill Sarvam TTS!
    os.makedirs("audio_cache", exist_ok=True)
    disk_hash = hashlib.md5(f"{clean_text}|{target_sample_rate}|{effective_speaker}|{effective_pace}".encode("utf-8")).hexdigest()
    disk_path = os.path.join("audio_cache", f"tts_{disk_hash}.pcm")
    if os.path.exists(disk_path):
        try:
            with open(disk_path, "rb") as df:
                pcm_bytes = df.read()
            if pcm_bytes:
                _PCM_CACHE[cache_key] = pcm_bytes
                return pcm_bytes
        except Exception:
            pass

    audio = client.text_to_speech.convert(
        text=clean_text,
        language_code=language_code,
        model=TTS_MODEL,
        speaker=effective_speaker,
        pace=effective_pace,
        speech_sample_rate=target_sample_rate
    )

    combined_audio = b""
    for i, chunk in enumerate(audio.audios):
        decoded = base64.b64decode(chunk)
        if i == 0:
            combined_audio = decoded
        else:
            d_pos = decoded.find(b"data")
            if d_pos != -1:
                combined_audio += decoded[d_pos + 8:]

    if len(audio.audios) > 1:
        total_size = len(combined_audio) - 8
        combined_audio = (
            combined_audio[:4]
            + total_size.to_bytes(4, "little")
            + combined_audio[8:]
        )
        d_pos = combined_audio.find(b"data")
        if d_pos != -1:
            data_size = len(combined_audio) - d_pos - 8
            combined_audio = (
                combined_audio[: d_pos + 4]
                + data_size.to_bytes(4, "little")
                + combined_audio[d_pos + 8:]
            )

    with wave.open(io.BytesIO(combined_audio), "rb") as wf:
        source_rate = wf.getframerate()
        raw_audio = wf.readframes(wf.getnframes())

    if source_rate != target_sample_rate:
        audio_array = np.frombuffer(raw_audio, dtype="<i2")
        audio_array = resample_poly(audio_array, target_sample_rate, source_rate)
        audio_array = np.clip(audio_array, -32768, 32767).astype("<i2")
        pcm_bytes = audio_array.tobytes()
    else:
        pcm_bytes = raw_audio

    _PCM_CACHE[cache_key] = pcm_bytes
    try:
        with open(disk_path, "wb") as df:
            df.write(pcm_bytes)
    except Exception:
        pass

    return pcm_bytes


def generate_speech(
    text: str,
    output_file: str = "output.wav",
    language_code: str | None = None,
    speaker: str | None = None,
    pace: float | None = None
):
    detected_code = detect_language_code(text)
    if not language_code or language_code != detected_code or language_code not in ("hi-IN", "en-IN", "te-IN", "ml-IN", "ta-IN"):
        language_code = detected_code

    clean_text = clean_text_for_tts(text.strip(), language_code)

    effective_speaker = TTS_SPEAKER
    if speaker:
        s_low = str(speaker).lower()
        if s_low in ("female", "soft", "priya", "kavya"):
            effective_speaker = "priya"
        elif s_low in ("male", "hot", "kabir", "shubh"):
            effective_speaker = "kabir"
        else:
            effective_speaker = speaker

    if pace is not None:
        effective_pace = float(pace)
    elif language_code == "en-IN":
        if effective_speaker == "priya":
            effective_pace = 1.26
        elif effective_speaker == "kabir":
            effective_pace = 1.28
        else:
            effective_pace = 1.25
    elif effective_speaker == "priya":
        effective_pace = 1.24
    elif effective_speaker == "kabir":
        effective_pace = 1.18
    else:
        effective_pace = 1.18

    try:
        audio = client.text_to_speech.convert(
            text=clean_text,
            language_code=language_code,
            model=TTS_MODEL,
            speaker=effective_speaker,
            pace=effective_pace
        )

        save(
            audio,
            output_file
        )

        return output_file

    except Exception as e:
        print(
            "TTS ERROR:",
            type(e).__name__,
            repr(e)
        )
        raise