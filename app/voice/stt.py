import os
import re
import requests

from dotenv import load_dotenv


load_dotenv()


SARVAM_API_KEY = os.getenv(
    "SARVAM_API_KEY"
)


if not SARVAM_API_KEY:
    raise RuntimeError(
        "SARVAM_API_KEY is missing from .env"
    )


GURMUKHI_TO_HINDI = {
    "ਹਾਂਜੀ": "हाँ जी",
    "ਹਾਂ ਜੀ": "हाँ जी",
    "ਹਾਂ": "हाँ",
    "ਠੀਕ ਹੈ": "ठीक है",
    "ਠੀਕ": "ठीक",
    "ਨਹੀਂ": "नहीं",
    "ਓਕੇ": "ओके",
    "ਧੰਨਵਾਦ": "धन्यवाद",
}


def sanitize_non_punjabi_transcript(text: str) -> str:
    """
    Ensures Punjabi (Gurmukhi) or other unsupported regional scripts never leak
    into the voice agent. Maps common Gurmukhi affirmatives to Hindi and strips
    any remaining Gurmukhi characters.
    """
    if not text:
        return ""
    cleaned = text
    for pa_word, hi_word in GURMUKHI_TO_HINDI.items():
        cleaned = cleaned.replace(pa_word, hi_word)
    # Strip any remaining Gurmukhi Unicode block [\u0A00-\u0A7F]
    cleaned = re.sub(r"[\u0A00-\u0A7F]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


# Persistent HTTP session to avoid TCP/TLS handshake overhead on every turn
_STT_SESSION = requests.Session()


def transcribe_audio(
    file_path: str,
    language_code: str = "en-IN"
) -> str:

    url = (
        "https://api.sarvam.ai/"
        "speech-to-text"
    )

    headers = {
        "api-subscription-key":
            SARVAM_API_KEY
    }

    # Strictly allow only ta-IN, ml-IN, te-IN, en-IN, or hi-IN (never unknown or pa-IN)
    if language_code in ("ta-IN", "ta"):
        effective_lang = "ta-IN"
    elif language_code in ("ml-IN", "ml"):
        effective_lang = "ml-IN"
    elif language_code in ("te-IN", "te"):
        effective_lang = "te-IN"
    elif language_code in ("hi-IN", "hi"):
        effective_lang = "hi-IN"
    else:
        effective_lang = "en-IN"

    with open(
        file_path,
        "rb"
    ) as audio_file:

        files = {
            "file": (
                "audio.wav",
                audio_file,
                "audio/wav"
            )
        }

        data = {
            "model":
                "saarika:v2.5",

            "language_code":
                effective_lang
        }

        response = _STT_SESSION.post(
            url,
            headers=headers,
            files=files,
            data=data,
            timeout=(3.0, 10.0)
        )
    if not response.ok:

        print(
            "STT response:",
            response.text
        )

    response.raise_for_status()

    result = response.json()

    raw_transcript = result.get(
        "transcript",
        ""
    )
    return sanitize_non_punjabi_transcript(raw_transcript)