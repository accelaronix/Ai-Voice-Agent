from app.agent.engine import VoiceAgent

def run_test(title: str, user_inputs: list[str], product: str = "Macbook M6"):
    print("\n" + "=" * 60)
    print(f"TEST: {title}")
    print("=" * 60)
    agent = VoiceAgent(
        name="Priyanshu",
        phone="9876543210",
        product_name=product,
        default_address="Jav tower, H-17 sector-63, noida Uttar Pradesh, 201309"
    )
    opening = agent.start()
    print(f"[Turn 0] AI: {opening}")
    
    for idx, u_input in enumerate(user_inputs, start=1):
        print(f"[Turn {idx}] Customer: {u_input}")
        reply = agent.process(u_input)
        print(f"[Turn {idx}] AI (State: {agent.state}): {reply}")
        if agent.state == "closed":
            print(f"--> Result: Confirmed Phone={agent.confirmed_phone}, Confirmed Addr={agent.confirmed_address}")
            break

def main():
    # Scenario 1: Case 1 - Pure decline -> User says YES to suggestions
    run_test("Case 1A: Pure decline -> Suggestion YES", [
        "No not interested",
        "Yes please send"
    ])

    # Scenario 2: Case 1 - Pure decline -> User says NO to suggestions
    run_test("Case 1B: Pure decline -> Suggestion NO", [
        "Nahi chahiye",
        "No thanks"
    ])

    # Scenario 3: Case 2 - Alternate product (exact user log) -> Suggestion YES
    run_test("Case 2A: Alternate Product (User exact quote) -> Suggestion YES", [
        "No, I mean, just saying ASUS Sonic Master.",
        "Yes"
    ])

    # Scenario 4: Case 2 - Alternate product -> Suggestion NO
    run_test("Case 2B: Alternate Product -> Suggestion NO", [
        "No I want Dell laptop",
        "No problem, bye"
    ])

    # Scenario 5: COD NO
    run_test("Path: Interest YES, COD NO", [
        "Yes I am interested",
        "No don't order it"
    ])

    # Scenario 6: Full flow - Existing Address Confirmed
    run_test("Path: Full flow - Address YES", [
        "Yes I am interested",
        "Yes please order cash on delivery",
        "My number is 9876543210",
        "Yes this is my address"
    ])

    # Scenario 7: Full flow - Hindi Address NO -> Spoken New Address with Pin Code -> Repeat Confirmation -> Confirmed
    run_test("Path: Hindi Address Changed -> Spoken New Address -> Confirm Repeat", [
        "हां हां जी।",
        "हां हां जी।",
        "Haan, toh it's 7819048206.",
        "हाँ नहीं यह नहीं है मेरा एड्रेस चेंज हो गया है",
        "फ्लैट 801 टावर बी स्टेलर हाइट्स सेक्टर 137 नोएडा 201305",
        "हाँ कन्फर्म कर दो"
    ])

    # Scenario 8: Full flow - English Address Changed -> Spoken New Address -> Confirm Repeat
    run_test("Path: English Address Changed -> Spoken New Address -> Confirm Repeat", [
        "Yes I am interested",
        "Yes please order cash on delivery",
        "9876543210",
        "No this is not my address, it is changed",
        "Flat 402 Lotus Apartment Sector 62 Noida 201309",
        "Yes please confirm it"
    ])

if __name__ == "__main__":
    main()

