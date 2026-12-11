from app.agent.engine import VoiceAgent

def run_scenario(title: str, user_inputs: list[str]):
    print("\n" + "=" * 60)
    print(f"SCENARIO: {title}")
    print("=" * 60)
    agent = VoiceAgent("शुभम")
    ai_reply = agent.start()
    print(f"[Turn 0] AI: {ai_reply}")

    for idx, user_input in enumerate(user_inputs, start=1):
        print(f"[Turn {idx}] User: {user_input}")
        ai_reply = agent.process(user_input)
        print(f"[Turn {idx}] AI (State: {agent.state}, Lang: {agent.current_language}): {ai_reply}")
        if agent.state == "closed":
            print(f"--> Call closed successfully at Turn {idx}!")
            break

def main():
    # Scenario 1: Purchase YES (Hindi)
    run_scenario(
        "Hindi - Purchase YES",
        [
            "हाँ बोलिए",                  # Permission
            "हिंदी",                      # Language -> Directly offers cart items + 15% discount
            "हाँ खरीदना चाहता हूँ",       # Purchase YES -> Sends coupon & ends call
        ]
    )

    # Scenario 2: Purchase NO (Hindi -> Informs 15-day auto removal or app removal & ends call)
    run_scenario(
        "Hindi - Purchase NO",
        [
            "हाँजी",                      # Permission
            "Hinglish",                   # Language -> Directly offers cart items + 15% discount
            "नहीं अभी नहीं चाहिए",        # Purchase NO -> Auto-removal info & ends call
        ]
    )

    # Scenario 3: English Flow - Purchase YES
    run_scenario(
        "English - Purchase YES",
        [
            "Yes sure",                   # Permission
            "English",                    # Language -> Directly offers cart items + 15% discount
            "Yes I want to buy it",       # Purchase YES -> Sends coupon & ends call
        ]
    )

    # Scenario 4: English Flow - Purchase NO (Informs 15-day auto removal or app removal & ends call)
    run_scenario(
        "English - Purchase NO",
        [
            "Yes sure",                   # Permission
            "English",                    # Language -> Directly offers cart items + 15% discount
            "No",                         # Purchase NO -> Auto-removal info & ends call
        ]
    )

if __name__ == "__main__":
    main()
