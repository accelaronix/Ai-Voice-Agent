import sys
from fastapi.testclient import TestClient
from main import app
from app.database.db import SessionLocal
from app.database.models import Lead
from app.agent.engine import VoiceAgent

client = TestClient(app)

def test_full_pipeline():
    print("\n--- 1. Testing Dashboard Endpoint ---")
    res = client.get("/dashboard")
    assert res.status_code == 200
    assert "Snapdeal AI Calling" in res.text
    print("✓ Dashboard loads successfully!")

    print("\n--- 2. Testing CSV Upload ---")
    with open("sample_snapdeal_leads.csv", "rb") as f:
        res = client.post("/leads/upload", files={"file": ("sample_snapdeal_leads.csv", f, "text/csv")})
    assert res.status_code == 200
    data = res.json()
    print("Upload result:", data)
    assert data["success"] is True

    print("\n--- 3. Testing Leads List ---")
    res = client.get("/leads")
    leads = res.json()
    print(f"✓ Found {len(leads)} leads in database:")
    for l in leads:
        print(f"  ID={l['id']}: {l['name']} ({l['phone']}) - Product: {l['product_name']}, Addr: {l['default_address'][:30]}...")

    print("\n--- 4. Testing End-to-End Voice Flow for Shubham (ID matching / DB update) ---")
    shubham_lead = next(l for l in leads if l["name"] == "Shubham")
    
    agent = VoiceAgent(
        name=shubham_lead["name"],
        phone=shubham_lead["phone"],
        product_name=shubham_lead["product_name"],
        default_address=shubham_lead["default_address"],
        lead_id=shubham_lead["id"]
    )

    # Turn 0: Greeting
    opening = agent.start()
    print(f"[Turn 0] AI: {opening}")
    assert "Shubham" in opening
    assert "Denim Jeans Size 32" in opening

    # Turn 1: Interest YES
    reply = agent.process("Yes I am interested")
    print(f"[Turn 1] Customer: Yes I am interested -> AI: {reply}")
    assert "cash on delivery" in reply.lower()

    # Turn 2: COD YES
    reply = agent.process("Yes please order it cash on delivery")
    print(f"[Turn 2] Customer: Yes COD -> AI: {reply}")
    assert "phone number" in reply.lower()

    # Turn 3: Phone number confirmation
    reply = agent.process("My number is 9341530346")
    print(f"[Turn 3] Customer: 9341530346 -> AI: {reply}")
    assert "Lotus Tower" in reply

    # Turn 4: Customer says address is wrong and gives new address in next turn
    reply = agent.process("No this is not my address")
    print(f"[Turn 4] Customer: No this is not my address -> AI: {reply}")
    assert "address with pin code" in reply.lower()

    # Turn 5: Customer speaks new address
    new_addr = "Flat 801 Tower B Stellar Heights Sector 137 Expressway Noida"
    reply = agent.process(new_addr)
    print(f"[Turn 5] Customer: {new_addr} -> AI: {reply}")
    assert "confirm" in reply.lower()

    # Turn 6: Customer confirms spoken address
    reply = agent.process("Yes please confirm it")
    print(f"[Turn 6] Customer: Yes please confirm it -> AI: {reply}")
    assert "order is confirmed" in reply.lower()
    assert agent.state == "closed"

    print("\n--- 5. Verifying DB Record after Voice Call ---")
    res = client.get("/leads")
    updated_leads = res.json()
    updated_shubham = next(l for l in updated_leads if l["id"] == shubham_lead["id"])
    print(f"Updated Status: {updated_shubham['status']}")
    print(f"Confirmed Phone: {updated_shubham['confirmed_phone']}")
    print(f"Confirmed Address: {updated_shubham['confirmed_address']}")
    print(f"Delivery Date: {updated_shubham['delivery_date']}")

    assert updated_shubham["status"] == "confirmed"
    assert updated_shubham["confirmed_phone"] == "9341530346"
    assert updated_shubham["confirmed_address"] == new_addr
    assert len(updated_shubham["delivery_date"]) > 3
    print("✓ Address and Order Status successfully captured in database!")

    print("\n--- 6. Testing CSV Export Endpoint ---")
    res = client.get("/leads/export")
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "Recording URL" in res.text
    assert new_addr in res.text
    print("✓ CSV export contains updated address and Recording URL column!")

    print("\n--- 7. Testing Call Audio Simulation, Streaming & Direct Playback ---")
    sim_res = client.post(f"/leads/{shubham_lead['id']}/simulate")
    assert sim_res.status_code == 200
    sim_data = sim_res.json()
    assert sim_data["success"] is True
    assert "recording_url" in sim_data
    assert sim_data["recording_url"].startswith("/recordings/")
    print(f"✓ Simulation generated recording URL: {sim_data['recording_url']}")

    # Test downloading/streaming the WAV file
    audio_res = client.get(sim_data["recording_url"])
    assert audio_res.status_code == 200
    assert "audio" in audio_res.headers.get("content-type", "")
    assert len(audio_res.content) > 1000
    print(f"✓ Audio file streamable & downloadable! Size: {len(audio_res.content)} bytes")
    print("\nALL SYSTEM TESTS PASSED SUCCESSFULLY! 🚀")

if __name__ == "__main__":
    test_full_pipeline()
