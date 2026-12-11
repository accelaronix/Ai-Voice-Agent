from dotenv import load_dotenv
from fastapi import APIRouter
from pydantic import BaseModel

from app.telephony.plivo_client import start_outbound_call

load_dotenv(override=True)

router = APIRouter(
    prefix="/calls",
    tags=["Calls"]
)


class TestCallRequest(BaseModel):
    phone: str


@router.post("/test")
def test_call(data: TestCallRequest):
    phone = data.phone.strip()
    result = start_outbound_call(phone=phone)
    return result