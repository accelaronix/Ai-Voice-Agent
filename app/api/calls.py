import os
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.telephony.exotel import start_outbound_call

load_dotenv()

router = APIRouter(
    prefix="/calls",
    tags=["Calls"]
)


class TestCallRequest(BaseModel):
    phone: str


@router.post("/test")
def test_call(data: TestCallRequest):
    stream_url = os.getenv("EXOTEL_STREAM_URL")

    if not stream_url:
        raise HTTPException(
            status_code=500,
            detail="EXOTEL_STREAM_URL is not configured in .env."
        )

    phone = data.phone.strip()

    result = start_outbound_call(
        phone=phone,
        stream_url=stream_url
    )

    return result