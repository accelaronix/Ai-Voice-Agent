from app.agent.engine import VoiceAgent


def main():
    print("\n" + "=" * 50)
    print("AI VOICE AGENT (DEEPSEEK REASONING ENGINE TEST)")
    print("=" * 50)
    print("Type your messages as the customer.")
    print("Type 'exit' to quit.\n")

    agent = VoiceAgent("Priyanshu")
    first_message = agent.start()
    print(f"AI: {first_message}\n")

    while True:
        try:
            customer_text = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            break

        if not customer_text or customer_text.lower() in ["exit", "quit"]:
            break

        ai_reply = agent.process(customer_text)
        print(f"\nAI: {ai_reply}\n")

        if agent.state == "closed":
            print("=" * 50)
            print("CALL ENDED AUTOMATICALLY (Agent State: closed)")
            print("=" * 50)
            break


if __name__ == "__main__":
    main()
