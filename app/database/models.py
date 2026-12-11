from sqlalchemy import Column, Integer, String, DateTime
from datetime import datetime

from app.database.db import Base


class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    phone = Column(String, nullable=False, index=True)
    email = Column(String, nullable=True)
    
    # Snapdeal legacy fields (preserved for backwards-compatibility)
    product_name = Column(String, nullable=True, default="LEWEL Grey Oversized T-Shirt")
    default_address = Column(String, nullable=True, default="Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309")
    confirmed_phone = Column(String, nullable=True)
    confirmed_address = Column(String, nullable=True)
    delivery_date = Column(String, nullable=True)
    
    # Orange Retail Finance fields
    loan_id = Column(String, nullable=True)                    # e.g., "ORFIL-TW-94812"
    loan_type = Column(String, nullable=True)                  # "Two Wheeler Loan", "Micro Loan Against Property (MLAP)", "Housing Loan"
    emi_amount = Column(Integer, nullable=True)                # e.g., 4850
    due_date = Column(String, nullable=True)                   # e.g., "05 Nov 2026", "Due Today"
    overdue_days = Column(Integer, default=0)                  # 0 for soft reminder, >0 for hot overdue
    cibil_score = Column(Integer, default=740)                 # e.g., 740, 610
    call_type = Column(String, default="soft")                 # "soft" (courtesy/female voice) vs "hot" (escalation/male voice)
    
    # Repayment commitments
    payment_commitment_date = Column(String, nullable=True)    # e.g., "Today by 6 PM", "Tomorrow"
    payment_mode_preference = Column(String, nullable=True)    # e.g., "WhatsApp UPI Link", "Netbanking"
    
    # Status: pending, promised_to_pay, paid, disputed, refused, escalated, etc.
    status = Column(String, default="pending")
    source = Column(String, nullable=True)
    notes = Column(String, nullable=True)                      # JSON transcript dialogue turns
    recording_url = Column(String, nullable=True)              # WAV audio URL
    
    created_at = Column(DateTime, default=datetime.utcnow)
    call_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)