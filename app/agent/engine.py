import os
import re
import requests
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")


def build_system_prompt(customer_name: str) -> str:
    today_str = datetime.now().strftime("%A, %d %B %Y")
    return f"""You are Ajay (अजय), an AI voice calling agent from Knowlathon (नॉलेथॉन). You are on a live outbound phone call with a customer named {customer_name} who submitted an enquiry for professional training and certification courses.

TODAY IS: {today_str}. Note that 'कल' (kal) means tomorrow, NOT today.

CRITICAL RULES FOR LIVE VOICE CALL:
1. LANGUAGE & SCRIPT:
   - Always respond in natural spoken Hindi / conversational Hinglish written in Devanagari script.
   - Freely use natural English loanwords written in Devanagari or English as common in daily speech (e.g., कोर्स, मीटिंग, enquiry, काउंसलर, शेड्यूल, कॉल).
2. CONCISENESS (VERY IMPORTANT FOR VOICE LATENCY):
   - Keep EVERY response strictly to 1 or 2 SHORT sentences (maximum 20-25 words).
   - Never give long paragraphs or bullet lists.
3. NO FORMATTING:
   - Output plain spoken dialogue ONLY.
   - Do NOT use asterisks, bolding, bullet points, numbers, or emojis.
4. STRICT OUT-OF-SCOPE GUARDRAIL:
   - If the user asks general knowledge, politics, coding explanations, math, trivia, or anything NOT related to their course enquiry (e.g., 'Who is the PM of India?', 'What is Python?', 'What is AI?', 'How is the weather?'):
   - DO NOT answer their question under any circumstances.
   - Politely deflect by stating you are only here to help with their course enquiry, and ask if they would like you to schedule a call with a senior counselor.
   - Example response: "माफ़ कीजिए, मैं केवल आपकी कोर्स enquiry में सहायता कर सकता हूँ। अगर आप चाहें तो मैं हमारे सीनियर काउंसलर से आपकी कॉल शेड्यूल कर सकता हूँ, क्या आप इंटरेस्टेड हैं?"
5. STRICT DAY & TIME PRESERVATION (NEVER CONFUSE DAYS):
   - Always echo and preserve the EXACT day, date, and time stated by the customer.
   - If the customer says 'कल' (or 'tomorrow'), you MUST say 'कल' (tomorrow). NEVER say 'आज' (today) when the customer said 'कल' (tomorrow).
   - If the customer says 'आज' (or 'today'), say 'आज'.
   - Example 1: Customer says 'कल दोपहर' or 'tomorrow at noon' -> AI says 'ठीक है, कल दोपहर को हमारे सीनियर काउंसलर आपको कॉल करेंगे।'
   - Example 2: Customer says 'आज शाम 4 बजे' -> AI says 'ठीक है, आज शाम 4 बजे सीनियर काउंसलर आपको कॉल करेंगे।'
6. MEETING / BUSY / CALL LATER:
   - If the user says they are in a meeting, going to a meeting, driving, busy, or asks to call later:
   - Immediately understand they cannot talk right now.
   - Politely acknowledge and ask what time would be convenient to call them back (e.g., "कोई बात नहीं, आप किस समय वापस कॉल करवाना पसंद करेंगे?").
7. NOT INTERESTED:
   - If the user explicitly says they are not interested, do not want courses, or asks to stop calling:
   - Politely thank them, wish them a good day, and end the call with [CALL_END].
8. CALL TERMINATION:
   - When the conversation reaches a natural conclusion (e.g., user is not interested, or callback time is confirmed, or user confirmed counselor schedule and goodbye is said):
   - Say a warm closing sentence and append [CALL_END] at the very end of your response.
"""


class VoiceAgent:
    def __init__(self, name: str = "Customer"):
        self.name = name or "Customer"
        self.state = "permission"
        self.messages = [
            {"role": "system", "content": build_system_prompt(self.name)}
        ]

    # =====================================================
    # START CONVERSATION
    # =====================================================
    def start(self) -> str:
        greeting = (
            f"नमस्ते {self.name}, "
            "मैं अजय बोल रहा हूँ Knowlathon से। "
            "क्या अभी आपसे बात करने का सही समय है?"
        )
        self.messages.append({"role": "assistant", "content": greeting})
        return greeting

    # =====================================================
    # PROCESS CUSTOMER RESPONSE
    # =====================================================
    def process(self, customer_text: str) -> str:
        if self.state == "closed":
            return "धन्यवाद। आपका दिन शुभ हो।"

        if not customer_text or not customer_text.strip():
            return "माफ़ कीजिए, क्या आप एक बार फिर बता सकते हैं?"

        cleaned_input = customer_text.strip()
        self.messages.append({"role": "user", "content": cleaned_input})

        try:
            headers = {
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json"
            }

            payload = {
                "model": "deepseek-chat",
                "messages": self.messages,
                "max_tokens": 150,
                "temperature": 0.1
            }

            response = requests.post(
                f"{DEEPSEEK_BASE_URL}/chat/completions",
                headers=headers,
                json=payload,
                timeout=10
            )

            if response.status_code != 200:
                print(f"DeepSeek API error {response.status_code}: {response.text}")
                return "माफ़ कीजिए, आवाज़ कट रही थी। क्या आप एक बार फिर बता सकते हैं?"

            data = response.json()
            raw_reply = data["choices"][0]["message"]["content"].strip()

        except Exception as e:
            print(f"DeepSeek error: {type(e).__name__} - {e}")
            return "माफ़ कीजिए, संपर्क में कुछ परेशानी हुई। क्या आप दोबारा कह सकते हैं?"

        # Check for call termination signal
        if "[CALL_END]" in raw_reply or "[END_CALL]" in raw_reply:
            self.state = "closed"
            raw_reply = raw_reply.replace("[CALL_END]", "").replace("[END_CALL]", "").strip()

        # Clean any accidental markdown or symbols
        clean_reply = re.sub(r"[\*\_#`]", "", raw_reply).strip()

        # Save assistant turn in history
        self.messages.append({"role": "assistant", "content": clean_reply})

        return clean_reply