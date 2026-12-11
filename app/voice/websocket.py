import asyncio
import base64
from collections import deque
import os
import re
import time
import uuid
import wave
from datetime import datetime

import numpy as np
import webrtcvad

from fastapi import (
    APIRouter,
    WebSocket,
    WebSocketDisconnect
)

from app.voice.stt import transcribe_audio
from app.voice.tts import generate_speech, get_or_generate_pcm
from app.agent.engine import (
    VoiceAgent,
    find_lead_by_phone,
    find_lead_by_id,
    get_most_recent_lead
)
from app.telephony.plivo_client import hangup_call


router = APIRouter()


# =========================================================
# AUDIO CONFIGURATION
# =========================================================

PLIVO_SAMPLE_RATE = 16000
EXOTEL_SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1

FRAME_DURATION_MS = 20

FRAME_SIZE_BYTES = int(
    EXOTEL_SAMPLE_RATE
    * (FRAME_DURATION_MS / 1000)
    * SAMPLE_WIDTH
)


# =========================================================
# VAD CONFIGURATION
# =========================================================

# Telephony aggressiveness 2 filters out phone line static and ambient room hum
vad = webrtcvad.Vad(2)

# 800ms (0.8 seconds) silence detection allows crisp conversational turns
END_SILENCE_MS = 800
END_SILENCE_FRAMES = int(END_SILENCE_MS / FRAME_DURATION_MS)

# 160ms (8 frames) catches real spoken words while rejecting line clicks and transient noise
MIN_SPEECH_MS = 160
MIN_SPEECH_FRAMES = int(MIN_SPEECH_MS / FRAME_DURATION_MS)

# 30.0s max continuous utterance cap prevents cutting off customers during detailed explanations
MAX_SPEECH_FRAMES = int(30000 / FRAME_DURATION_MS)

# Calibrated RMS energy threshold for 16-bit PCM frame:
# Phone line static/room hum is RMS 20..185; real human speech is RMS 350..2900.
MIN_FRAME_RMS = 200
MIN_UTTERANCE_RMS = 240
MIN_UTTERANCE_PEAK = 2000


def is_real_speech_frame(frame: bytes, sample_rate: int) -> bool:
    """
    Combines calibrated noise-floor gate with WebRTC VAD(2) so phone static,
    room hum, and line clicks are ignored while human speech is reliably detected.
    """
    try:
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
        if samples.size == 0:
            return False
        rms = float(np.sqrt(np.mean(samples * samples)))
        if rms < MIN_FRAME_RMS:
            return False
        return vad.is_speech(frame, sample_rate)
    except Exception:
        return False


def is_valid_customer_utterance(audio_bytes: bytes) -> bool:
    """
    Verifies that a candidate utterance contains genuine vocal energy
    (peak >= 1600 and RMS >= 180) rather than background static or line hum.
    """
    try:
        if not audio_bytes or len(audio_bytes) < 1280:
            return False
        samples = np.frombuffer(audio_bytes, dtype="<i2").astype(np.float32)
        if samples.size == 0:
            return False
        rms = float(np.sqrt(np.mean(samples * samples)))
        peak = float(np.max(np.abs(samples)))
        if peak < MIN_UTTERANCE_PEAK or rms < MIN_UTTERANCE_RMS:
            log_call_debug(f"[VAD NOISE REJECTED] Utterance below vocal threshold (rms={rms:.1f}, peak={peak:.1f})")
            return False
        return True
    except Exception:
        return False


# =========================================================
# CALL DEBUG LOGGING
# =========================================================

def log_call_debug(msg: str):
    try:
        timestamp = datetime.now().strftime("%H:%M:%S")
        with open("call_debug.log", "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {msg}\n")
    except Exception:
        pass


def extract_stream_sid(msg: dict) -> str | None:
    """
    Extracts stream identifier whether provided by Plivo (streamId) or Exotel (stream_sid),
    at the root level or nested inside 'start' or 'media' sub-dictionaries.
    """
    if not isinstance(msg, dict):
        return None
    sid = msg.get("streamId") or msg.get("stream_id") or msg.get("streamSid") or msg.get("stream_sid")
    if sid:
        return str(sid)
    start = msg.get("start")
    if isinstance(start, dict):
        sid = start.get("streamId") or start.get("stream_id") or start.get("streamSid") or start.get("stream_sid")
        if sid:
            return str(sid)
    media = msg.get("media")
    if isinstance(media, dict):
        sid = media.get("streamId") or media.get("stream_id") or media.get("streamSid") or media.get("stream_sid")
        if sid:
            return str(sid)
    return None


# =========================================================
# SAVE CUSTOMER AUDIO
# =========================================================

def save_audio(
    audio_bytes: bytes,
    file_name: str,
    sample_rate: int = 16000
):
    with wave.open(file_name, "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(audio_bytes)


# =========================================================
# CALL RECORDER (FULL-DUPLEX CONVERSATION STITCHING)
# =========================================================

class CallRecorder:
    def __init__(self, call_sid: str, lead_id: int | None = None, sample_rate: int = 16000):
        self.call_sid = call_sid
        self.lead_id = lead_id
        self.sample_rate = sample_rate
        self.audio_chunks = []
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.finalized = False

    def add_ai_audio(self, pcm_bytes: bytes):
        if pcm_bytes:
            self.audio_chunks.append(pcm_bytes)
            # Add subtle 300ms pause after AI prompt
            self.audio_chunks.append(b"\x00" * int(self.sample_rate * 0.3 * 2))

    def add_customer_audio(self, pcm_bytes: bytes):
        if pcm_bytes:
            self.audio_chunks.append(pcm_bytes)
            # Add subtle 300ms pause after customer turn
            self.audio_chunks.append(b"\x00" * int(self.sample_rate * 0.3 * 2))

    def finalize(self) -> str | None:
        if self.finalized or not self.audio_chunks:
            return None
        self.finalized = True
        try:
            recordings_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "recordings")
            os.makedirs(recordings_dir, exist_ok=True)

            prefix = f"call_lead_{self.lead_id}" if self.lead_id else f"call_{self.call_sid}"
            filename = f"{prefix}_{self.timestamp}.wav"
            filepath = os.path.join(recordings_dir, filename)

            with wave.open(filepath, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.sample_rate)
                for chunk in self.audio_chunks:
                    wf.writeframes(chunk)

            rel_url = f"/recordings/{filename}"
            log_call_debug(f"[RECORDER FINALIZED] {filepath} ({rel_url})")

            # Associate with Lead in database
            if self.lead_id:
                from app.database.db import SessionLocal
                from app.database.models import Lead
                db = SessionLocal()
                lead = db.query(Lead).filter(Lead.id == self.lead_id).first()
                if lead:
                    lead.recording_url = rel_url
                    db.commit()
                    log_call_debug(f"[RECORDER] Saved recording_url={rel_url} to Lead #{self.lead_id}")
                db.close()
            return rel_url
        except Exception as e:
            log_call_debug(f"[RECORDER ERROR] Failed to save call recording: {e}")
            return None


# =========================================================
# SENTENCE CHUNKING HELPER FOR STREAMING TTS
# =========================================================

def split_into_speech_chunks(text: str) -> list[str]:
    """
    Splits text into naturally speakable sentence chunks based on punctuation:
    Hindi purna viram (।), full stop (.), question mark (?), exclamation mark (!).
    Merges very short phrases (< 3 words) with adjacent sentences to ensure
    smooth natural cadence without awkward micro-pauses.
    """
    clean = re.sub(r"\[CALL_END\]", "", text).strip()
    if not clean:
        return []

    # If the full phrase is already cached in _PCM_CACHE or is very short (<= 10 words), play as 1 unit
    from app.voice.tts import _PCM_CACHE
    if len(clean.split()) <= 10 or any(k[0] == clean for k in _PCM_CACHE.keys()):
        return [clean]

    raw_parts = [p.strip() for p in re.split(r"([।\.\?\!]+)", clean) if p.strip()]
    if not raw_parts:
        return [clean]

    chunks = []
    i = 0
    while i < len(raw_parts):
        part = raw_parts[i]
        if i + 1 < len(raw_parts) and re.match(r"^[।\.\?\!]+$", raw_parts[i + 1]):
            part = part + raw_parts[i + 1]
            i += 2
        else:
            i += 1
        if part.strip():
            chunks.append(part.strip())

    refined = []
    buffer = ""
    for c in chunks:
        if buffer:
            buffer = f"{buffer} {c}"
            if len(buffer.split()) >= 4:
                refined.append(buffer.strip())
                buffer = ""
        else:
            if len(c.split()) < 3 and len(chunks) > 1:
                buffer = c
            else:
                refined.append(c)
    if buffer:
        if refined:
            refined[-1] = f"{refined[-1]} {buffer}".strip()
        else:
            refined.append(buffer)

    return refined or [clean]


# =========================================================
# SEND AI AUDIO TO EXOTEL / PLIVO (STREAMING SENTENCE TTS)
# =========================================================

async def send_ai_audio(
    websocket: WebSocket,
    stream_sid_holder: dict | str,
    text: str,
    outgoing_state: dict,
    mark_events: dict,
    ai_speaking: asyncio.Event,
    language_code: str | None = None,
    sample_rate: int = 16000,
    recorder: CallRecorder | None = None,
    speaker: str | None = None
):
    # Clean control markers
    clean_text = text.replace("[CALL_END]", "").strip()
    if not clean_text:
        return

    # Resolve stream_sid from holder or string
    stream_sid = (
        stream_sid_holder.get("sid")
        if isinstance(stream_sid_holder, dict)
        else stream_sid_holder
    )

    # Wait up to 1.5 seconds if opening message runs before stream_sid is populated
    if not stream_sid:
        for _ in range(30):
            await asyncio.sleep(0.05)
            stream_sid = (
                stream_sid_holder.get("sid")
                if isinstance(stream_sid_holder, dict)
                else stream_sid_holder
            )
            if stream_sid:
                break

    if not stream_sid:
        log_call_debug(f"[ERROR] Cannot send AI audio: stream_sid missing! (text: {clean_text[:35]})")
        print(f"Cannot send AI audio: stream SID missing for text: {clean_text[:35]}")
        return

    chunks = split_into_speech_chunks(clean_text)
    if not chunks:
        return

    mark_name = f"tts-{uuid.uuid4().hex}"
    mark_complete = asyncio.Event()
    mark_events[mark_name] = mark_complete

    chunk_size = int(sample_rate * 0.1 * SAMPLE_WIDTH)
    packet_index = 0
    total_audio_bytes = 0

    ai_speaking.set()
    try:
        # CASE 1: Single sentence -> Generate & stream directly
        if len(chunks) == 1:
            pcm_start = time.perf_counter()
            pcm_audio = await asyncio.to_thread(
                get_or_generate_pcm,
                chunks[0],
                sample_rate,
                language_code,
                speaker
            )
            pcm_elapsed = time.perf_counter() - pcm_start
            log_call_debug(f"[PCM READY] {len(pcm_audio)} bytes PCM at {sample_rate}Hz in {pcm_elapsed:.3f}s (speaker={speaker}) for stream_sid={stream_sid}")

            if recorder and pcm_audio:
                recorder.add_ai_audio(pcm_audio)
            total_audio_bytes = len(pcm_audio)

            for position in range(0, len(pcm_audio), chunk_size):
                packet_index += 1
                chunk = pcm_audio[position : position + chunk_size]
                if len(chunk) < chunk_size:
                    chunk += b"\x00" * (chunk_size - len(chunk))

                encoded_audio = base64.b64encode(chunk).decode("utf-8")
                await websocket.send_json({
                    "event": "playAudio",
                    "streamId": str(stream_sid),
                    "media": {
                        "contentType": "audio/x-l16",
                        "sampleRate": sample_rate,
                        "payload": encoded_audio
                    }
                })

                outgoing_state["sequence"] += 1
                outgoing_state["chunk"] += 1
                outgoing_state["audio_ms"] += 100

                if packet_index > 4:
                    await asyncio.sleep(0.020)

        # CASE 2: Multi-sentence pipeline -> Sentence 1 streams immediately (<1s),
        # while Sentence 2, 3... synthesize concurrently in background queue!
        else:
            pcm_queue = asyncio.Queue()

            async def synth_producer():
                try:
                    for idx, c_text in enumerate(chunks):
                        c_start = time.perf_counter()
                        c_pcm = await asyncio.to_thread(
                            get_or_generate_pcm,
                            c_text,
                            sample_rate,
                            language_code,
                            speaker
                        )
                        c_elapsed = time.perf_counter() - c_start
                        log_call_debug(f"[STREAM TTS] Chunk {idx+1}/{len(chunks)} ready in {c_elapsed:.3f}s: {c_text[:30]}")
                        await pcm_queue.put(c_pcm)
                except Exception as ex:
                    log_call_debug(f"[STREAM TTS ERROR] Producer error: {ex}")
                finally:
                    await pcm_queue.put(None)

            synth_task = asyncio.create_task(synth_producer())

            try:
                while True:
                    pcm_chunk = await pcm_queue.get()
                    if pcm_chunk is None:
                        break

                    if recorder and pcm_chunk:
                        recorder.add_ai_audio(pcm_chunk)
                    total_audio_bytes += len(pcm_chunk)

                    for position in range(0, len(pcm_chunk), chunk_size):
                        packet_index += 1
                        chunk = pcm_chunk[position : position + chunk_size]
                        if len(chunk) < chunk_size:
                            chunk += b"\x00" * (chunk_size - len(chunk))

                        encoded_audio = base64.b64encode(chunk).decode("utf-8")
                        await websocket.send_json({
                            "event": "playAudio",
                            "streamId": str(stream_sid),
                            "media": {
                                "contentType": "audio/x-l16",
                                "sampleRate": sample_rate,
                                "payload": encoded_audio
                            }
                        })

                        outgoing_state["sequence"] += 1
                        outgoing_state["chunk"] += 1
                        outgoing_state["audio_ms"] += 100

                        if packet_index > 4:
                            await asyncio.sleep(0.020)
            finally:
                if not synth_task.done():
                    synth_task.cancel()

        log_call_debug(f"[AUDIO SENT] {packet_index} packets sent to Plivo for stream_sid={stream_sid}. Sending checkpoint: {mark_name}")

        # =================================================
        # PLAYBACK MARK / CHECKPOINT
        # =================================================
        sequence_number = outgoing_state["sequence"]
        await websocket.send_json({
            "event": "checkpoint",
            "streamId": str(stream_sid),
            "name": mark_name
        })
        outgoing_state["sequence"] += 1

        audio_duration_sec = total_audio_bytes / float(sample_rate * SAMPLE_WIDTH)
        send_duration = packet_index * 0.020
        remaining_playout = max(1.5, audio_duration_sec - send_duration + 3.0)

        try:
            await asyncio.wait_for(
                mark_complete.wait(),
                timeout=remaining_playout
            )
            log_call_debug(f"[MARK CONFIRMED] Plivo finished playing {mark_name}")
            # Brief 250ms settle window so handset acoustic reverberation clears before opening mic
            await asyncio.sleep(0.25)
        except asyncio.TimeoutError:
            log_call_debug(f"[MARK TIMEOUT] Playback buffer drained ({remaining_playout:.1f}s)")
        except asyncio.CancelledError:
            log_call_debug("[TTS CANCELLED] Task cancelled")
            raise
        except Exception as e:
            log_call_debug(f"[TTS ERROR] {type(e).__name__}: {e}")
    finally:
        ai_speaking.clear()
        mark_events.pop(mark_name, None)


# =========================================================
# CONVERSATION WORKER
# =========================================================

NOISE_HALLUCINATIONS = {
    "hmm", "hm", "uh", "um", "ah", "oh", "eh", "mm", "mhm", "huh",
    "अं", "हम्म", "हं", "उम", "आह", "ओह"
}


async def conversation_worker(
    utterance_queue: asyncio.Queue,
    call_sid: str,
    agent: VoiceAgent,
    websocket: WebSocket,
    stream_sid_holder: dict,
    outgoing_state: dict,
    mark_events: dict,
    ai_speaking: asyncio.Event,
    sample_rate_holder: dict,
    recorder: CallRecorder | None = None
):
    utterance_number = 0

    while True:
        audio_bytes = await utterance_queue.get()
        if audio_bytes is None:
            utterance_queue.task_done()
            break

        # Ignore anything queued while AI was speaking or below vocal energy threshold
        if ai_speaking.is_set() or not is_valid_customer_utterance(audio_bytes):
            utterance_queue.task_done()
            continue

        utterance_number += 1
        file_name = f"utterance_{call_sid}_{utterance_number}.wav"
        current_rate = sample_rate_holder.get("rate", EXOTEL_SAMPLE_RATE)

        try:
            save_audio(audio_bytes, file_name, sample_rate=current_rate)

            # =================================================
            # STT
            # =================================================
            stt_start = time.perf_counter()
            agent_lang = getattr(agent, "current_language", "ta")
            if agent_lang in ("ta", "ta-IN"):
                stt_lang = "ta-IN"
            elif agent_lang in ("ml", "ml-IN"):
                stt_lang = "ml-IN"
            elif agent_lang in ("te", "te-IN"):
                stt_lang = "te-IN"
            elif agent_lang in ("hi", "hi-IN"):
                stt_lang = "hi-IN"
            else:
                stt_lang = "en-IN"

            transcript = await asyncio.to_thread(
                transcribe_audio,
                file_name,
                stt_lang
            )
            # If primary STT returned empty, fallback to alternate language
            if not transcript or not transcript.strip():
                fallback_lang = "en-IN" if stt_lang != "en-IN" else ("ta-IN" if hasattr(agent, "loan_id") else "hi-IN")
                try:
                    transcript = await asyncio.to_thread(
                        transcribe_audio,
                        file_name,
                        fallback_lang
                    )
                except Exception:
                    pass

            stt_elapsed = time.perf_counter() - stt_start
            log_call_debug(f"[STT] Completed in {stt_elapsed:.2f}s: {transcript}")

            if not transcript or not transcript.strip():
                continue

            transcript = transcript.strip()
            clean_token = re.sub(r"[^\w\u0900-\u097F\u0B80-\u0BFF\u0D00-\u0D7F]+", "", transcript.lower()).strip()

            # Filter out ambient noise / throat-clear hallucinations ('Hmm', 'Uh', 'Um')
            if not clean_token or clean_token in NOISE_HALLUCINATIONS:
                log_call_debug(f"[STT NOISE IGNORED] Ignored non-lexical filler: {transcript}")
                continue

            # On the initial support greeting ('How may I help you today?'), ignore isolated 1-word 'okay'/'ok'
            # hallucinations caused by handset pickup noise so the agent waits for the actual query
            if (
                getattr(agent, "call_type", "") == "support"
                and getattr(agent, "turn_count", 0) == 0
                and clean_token in {"okay", "ok"}
                and len(audio_bytes) < current_rate * SAMPLE_WIDTH * 1.0
            ):
                log_call_debug(f"[STT PICKUP NOISE IGNORED] Ignored short pickup hallucination on turn 0: {transcript}")
                continue

            # Record verified customer utterance in call recording
            if recorder and audio_bytes:
                recorder.add_customer_audio(audio_bytes)

            print("Customer:", transcript)

            # =================================================
            # AGENT LOGIC
            # =================================================
            agent_start = time.perf_counter()
            ai_response = await asyncio.to_thread(
                agent.process,
                transcript
            )
            agent_elapsed = time.perf_counter() - agent_start
            log_call_debug(f"[AGENT] Processed in {agent_elapsed:.3f}s: {ai_response}")
            print("AI:", ai_response)

            # Record turn in call_debug.log
            try:
                with open("call_debug.log", "a", encoding="utf-8") as f:
                    f.write(
                        f"[{datetime.now().strftime('%H:%M:%S')}] "
                        f"Customer: {transcript} | "
                        f"AI ({getattr(agent, 'current_language', 'hi')}): {ai_response}\n"
                    )
            except Exception:
                pass

            lang_code_map = {"hi": "hi-IN", "en": "en-IN", "ta": "ta-IN", "ml": "ml-IN", "te": "te-IN"}
            target_lang = lang_code_map.get(getattr(agent, "current_language", "ta"), "ta-IN")
            clean_speech = ai_response.replace("[CALL_END]", "").strip()

            # =================================================
            # TTS -> EXOTEL
            # =================================================
            await send_ai_audio(
                websocket,
                stream_sid_holder,
                clean_speech,
                outgoing_state,
                mark_events,
                ai_speaking,
                language_code=target_lang,
                sample_rate=current_rate,
                recorder=recorder,
                speaker=getattr(agent, "speaker", None)
            )

            # Drain any residual noise queued while AI was speaking
            while not utterance_queue.empty():
                try:
                    stale = utterance_queue.get_nowait()
                    utterance_queue.task_done()
                    if stale is None:
                        await utterance_queue.put(None)
                        break
                except Exception:
                    break

            # =================================================
            # END CONVERSATION
            # =================================================
            if agent.state == "closed" or "[CALL_END]" in ai_response:
                agent.state = "closed"
                log_call_debug("[CALL CLOSING] Final AI response played. Finalizing call audio recording...")
                if recorder:
                    recorder.finalize()

                await asyncio.sleep(2.0)

                # 1. Hang up active call via Plivo REST API
                if call_sid and call_sid != "unknown":
                    try:
                        log_call_debug(f"[PLIVO HANGUP] Call UUID: {call_sid}")
                        await asyncio.to_thread(hangup_call, call_sid)
                    except Exception as e:
                        log_call_debug(f"[PLIVO HANGUP ERROR] {e}")

                # 2. Close WebSocket connection cleanly
                try:
                    await websocket.close(code=1000)
                except Exception:
                    pass

                return

        except asyncio.CancelledError:
            raise
        except Exception as e:
            log_call_debug(f"[CONVERSATION ERROR] {e}")
        finally:
            if os.path.exists(file_name):
                try:
                    os.remove(file_name)
                except Exception:
                    pass
            utterance_queue.task_done()


# =========================================================
# EXOTEL WEBSOCKET ROUTE
# =========================================================

@router.websocket("/voice/media")
@router.websocket("/media")
async def voice_media(websocket: WebSocket):
    await websocket.accept()
    log_call_debug(f"[WEBSOCKET ACCEPTED] path={websocket.url.path}, query={websocket.url.query}")

    call_start_time = None
    call_sid = "unknown"
    stream_sid_holder = {"sid": None}
    sample_rate_holder = {"rate": EXOTEL_SAMPLE_RATE}
    recorder = None

    frame_buffer = bytearray()
    utterance_buffer = bytearray()
    pre_roll = deque(maxlen=5)

    speech_frame_count = 0
    silence_frame_count = 0
    is_speaking = False

    utterance_queue = asyncio.Queue()
    conversation_task = None
    opening_tts_task = None
    agent = None

    ai_speaking = asyncio.Event()
    mark_events = {}

    outgoing_state = {
        "sequence": 1,
        "chunk": 1,
        "audio_ms": 0
    }

    try:
        while True:
            message = await websocket.receive_json()
            event = message.get("event")

            # Continuously capture stream_sid from any message that contains it
            extracted_sid = extract_stream_sid(message)
            if extracted_sid and not stream_sid_holder["sid"]:
                stream_sid_holder["sid"] = extracted_sid
                log_call_debug(f"[STREAM SID DETECTED] sid={extracted_sid}")

            # =================================================
            # CONNECTED
            # =================================================
            if event == "connected":
                log_call_debug(f"[EVENT connected] {message}")

            # =================================================
            # START
            # =================================================
            elif event == "start":
                call_start_time = time.time()
                start_data = message.get("start", {})
                call_sid = (
                    start_data.get("callId")
                    or start_data.get("call_uuid")
                    or start_data.get("call_sid")
                    or start_data.get("callSid")
                    or message.get("callId")
                    or message.get("call_uuid")
                    or websocket.query_params.get("call_uuid")
                    or "unknown"
                )

                extracted_sid = (
                    start_data.get("streamId")
                    or start_data.get("stream_id")
                    or message.get("streamId")
                    or message.get("stream_id")
                    or extract_stream_sid(message)
                )
                if extracted_sid:
                    stream_sid_holder["sid"] = str(extracted_sid)

                media_format = (
                    start_data.get("mediaFormat")
                    or start_data.get("media_format")
                    or {}
                )
                neg_rate = media_format.get("sampleRate") or media_format.get("sample_rate")
                if neg_rate:
                    try:
                        sample_rate_holder["rate"] = int(neg_rate)
                    except Exception:
                        pass

                current_rate = sample_rate_holder["rate"]
                log_call_debug(f"[EVENT start] call_sid={call_sid}, stream_sid={stream_sid_holder['sid']}, rate={current_rate}Hz, format={media_format}")

                # =============================================
                # DYNAMIC LEAD RESOLUTION (INBOUND & OUTBOUND)
                # =============================================
                caller_phone = (
                    websocket.query_params.get("from")
                    or start_data.get("from")
                    or start_data.get("From")
                    or message.get("from")
                    or ""
                )
                callee_phone = (
                    websocket.query_params.get("to")
                    or start_data.get("to")
                    or start_data.get("To")
                    or message.get("to")
                    or ""
                )
                query_lead_id = websocket.query_params.get("lead_id")

                lead = None
                if query_lead_id:
                    try:
                        lead = find_lead_by_id(int(query_lead_id))
                    except Exception:
                        pass
                if not lead and caller_phone:
                    lead = find_lead_by_phone(caller_phone)
                if not lead and callee_phone:
                    lead = find_lead_by_phone(callee_phone)
                if not lead:
                    lead = get_most_recent_lead()

                call_type_param = (
                    websocket.query_params.get("call_type")
                    or (getattr(lead, "call_type", None) if lead else None)
                    or "soft"
                ).lower()

                lang_param = (
                    websocket.query_params.get("lang")
                    or websocket.query_params.get("language")
                    or getattr(lead, "preferred_language", None)
                    or getattr(lead, "language", None)
                    or "ta"
                ).lower()
                initial_lang = "en" if lang_param in ("en", "english", "en-in") else "ta"

                if lead:
                    agent = VoiceAgent(
                        name=lead.name,
                        phone=lead.phone,
                        loan_id=getattr(lead, "loan_id", None) or f"ORFIL-TW-{10000 + lead.id}",
                        loan_type=getattr(lead, "loan_type", None) or "Two Wheeler Loan",
                        emi_amount=getattr(lead, "emi_amount", None) or 4850,
                        due_date=getattr(lead, "due_date", None) or "05 November",
                        overdue_days=getattr(lead, "overdue_days", 0) if getattr(lead, "overdue_days", None) is not None else (0 if call_type_param == "soft" else 14),
                        cibil_score=getattr(lead, "cibil_score", 740) or (740 if call_type_param == "soft" else 610),
                        call_type=call_type_param,
                        language=initial_lang,
                        lead_id=lead.id,
                        product_name=getattr(lead, "product_name", None),
                        default_address=getattr(lead, "default_address", None),
                        confirmed_address=getattr(lead, "confirmed_address", None),
                        confirmed_phone=getattr(lead, "confirmed_phone", None)
                    )
                    log_call_debug(f"[ORANGE FINANCE LEAD MATCHED] ID={lead.id}, Name={lead.name}, Loan={agent.loan_type}, EMI={agent.emi_amount}, Type={call_type_param}, Lang={initial_lang}, Voice={agent.speaker}")
                    print(f"\n[CALL CONNECTED] Customer: {lead.name} ({call_type_param.title()} - {initial_lang.upper()})")
                else:
                    agent = VoiceAgent(
                        name="Priyanshu",
                        phone="9876543210",
                        loan_id="ORFIL-TW-94812",
                        loan_type="Two Wheeler Loan",
                        emi_amount=4850,
                        due_date="05 November",
                        overdue_days=0 if call_type_param == "soft" else 14,
                        cibil_score=740 if call_type_param == "soft" else 610,
                        call_type=call_type_param,
                        language=initial_lang
                    )
                    log_call_debug(f"[DEFAULT LEAD] Priyanshu, Type={call_type_param}, Lang={initial_lang}")
                    print(f"\n[CALL CONNECTED] Customer: Priyanshu ({call_type_param.title()} - {initial_lang.upper()})")

                # =============================================
                # INITIALIZE CALL RECORDER
                # =============================================
                lead_id = lead.id if lead else None
                recorder = CallRecorder(call_sid=call_sid, lead_id=lead_id, sample_rate=current_rate)

                # =============================================
                # START CUSTOMER RESPONSE WORKER
                # =============================================
                conversation_task = asyncio.create_task(
                    conversation_worker(
                        utterance_queue,
                        call_sid,
                        agent,
                        websocket,
                        stream_sid_holder,
                        outgoing_state,
                        mark_events,
                        ai_speaking,
                        sample_rate_holder,
                        recorder=recorder
                    )
                )

                # =============================================
                # OPENING MESSAGE
                # =============================================
                opening_message = agent.start()
                print("AI:", opening_message)
                log_call_debug(f"[OPENING MESSAGE] {opening_message}")

                cur_lang = getattr(agent, "current_language", "ta")
                if cur_lang in ("ta", "ta-IN"):
                    opening_lang = "ta-IN"
                elif cur_lang in ("ml", "ml-IN"):
                    opening_lang = "ml-IN"
                elif cur_lang in ("hi", "hi-IN"):
                    opening_lang = "hi-IN"
                elif cur_lang in ("te", "te-IN"):
                    opening_lang = "te-IN"
                else:
                    opening_lang = "en-IN"

                opening_tts_task = asyncio.create_task(
                    send_ai_audio(
                        websocket,
                        stream_sid_holder,
                        opening_message,
                        outgoing_state,
                        mark_events,
                        ai_speaking,
                        language_code=opening_lang,
                        sample_rate=current_rate,
                        recorder=recorder,
                        speaker=getattr(agent, "speaker", None)
                    )
                )

            # =================================================
            # PLAYBACK MARK / CHECKPOINT (Plivo playedStream or mark)
            # =================================================
            elif event in ("playedStream", "mark"):
                mark_name = message.get("name")
                if not mark_name:
                    mark_data = message.get("mark", {})
                    mark_name = mark_data.get("name")
                log_call_debug(f"[EVENT {event}] name={mark_name}")
                if mark_name and mark_name in mark_events:
                    mark_events[mark_name].set()

            # =================================================
            # MEDIA
            # =================================================
            elif event == "media":
                if agent and agent.state == "closed":
                    continue

                media = message.get("media", {})
                # Ignore incoming audio completely while AI is speaking to prevent handset echo / self-triggering
                if ai_speaking.is_set():
                    frame_buffer.clear()
                    utterance_buffer.clear()
                    pre_roll.clear()
                    speech_frame_count = 0
                    silence_frame_count = 0
                    is_speaking = False
                    continue

                payload = media.get("payload")
                if not payload:
                    continue

                try:
                    audio_bytes = base64.b64decode(payload)
                    frame_buffer.extend(audio_bytes)
                except Exception:
                    continue

                # =============================================
                # VAD
                # =============================================
                current_rate = sample_rate_holder.get("rate", EXOTEL_SAMPLE_RATE)
                current_frame_size = int(current_rate * (FRAME_DURATION_MS / 1000) * SAMPLE_WIDTH)

                while len(frame_buffer) >= current_frame_size:
                    frame = bytes(frame_buffer[:current_frame_size])
                    del frame_buffer[:current_frame_size]

                    if ai_speaking.is_set():
                        frame_buffer.clear()
                        utterance_buffer.clear()
                        pre_roll.clear()
                        speech_frame_count = 0
                        silence_frame_count = 0
                        is_speaking = False
                        break

                    speech_detected = is_real_speech_frame(frame, current_rate)

                    # SPEECH
                    if speech_detected:
                        if not is_speaking:
                            is_speaking = True
                            speech_frame_count = 0
                            silence_frame_count = 0
                            utterance_buffer.clear()
                            utterance_buffer.extend(b"".join(pre_roll))

                        utterance_buffer.extend(frame)
                        speech_frame_count += 1
                        silence_frame_count = 0

                        # Flush immediately if continuous speech hits max duration cap
                        if speech_frame_count >= MAX_SPEECH_FRAMES:
                            candidate_audio = bytes(utterance_buffer)
                            if is_valid_customer_utterance(candidate_audio):
                                log_call_debug("Customer speech reached max chunk length. Sending to STT...")
                                await utterance_queue.put(candidate_audio)
                            utterance_buffer.clear()
                            speech_frame_count = 0
                            silence_frame_count = 0
                            is_speaking = False

                    # SILENCE
                    else:
                        if is_speaking:
                            utterance_buffer.extend(frame)
                            silence_frame_count += 1

                            # Customer stopped talking (silence exceeded END_SILENCE_MS)
                            if silence_frame_count >= END_SILENCE_FRAMES:
                                if speech_frame_count >= MIN_SPEECH_FRAMES:
                                    # Trim excess trailing silence (keep ~100ms tail) so STT runs faster and cheaper
                                    tail_keep_bytes = int(current_rate * 0.10 * SAMPLE_WIDTH)
                                    trailing_silence_bytes = silence_frame_count * current_frame_size
                                    if len(utterance_buffer) > trailing_silence_bytes + tail_keep_bytes:
                                        trimmed_audio = bytes(utterance_buffer[: len(utterance_buffer) - trailing_silence_bytes + tail_keep_bytes])
                                    else:
                                        trimmed_audio = bytes(utterance_buffer)
                                    if is_valid_customer_utterance(trimmed_audio):
                                        log_call_debug(f"[VAD] Customer speech ended ({speech_frame_count} frames). Sending to STT...")
                                        await utterance_queue.put(trimmed_audio)

                                utterance_buffer.clear()
                                speech_frame_count = 0
                                silence_frame_count = 0
                                is_speaking = False
                        else:
                            pre_roll.append(frame)

            # =================================================
            # STOP
            # =================================================
            elif event == "stop":
                log_call_debug(f"[EVENT stop] {message}")

                if (
                    agent
                    and agent.state != "closed"
                    and is_speaking
                    and speech_frame_count >= MIN_SPEECH_FRAMES
                ):
                    await utterance_queue.put(bytes(utterance_buffer))

                duration = int(time.time() - call_start_time) if call_start_time else 0
                print(f"[CALL ENDED] Duration: {duration}s\n")
                break

    except WebSocketDisconnect:
        duration = int(time.time() - call_start_time) if call_start_time else 0
        print(f"[CALL ENDED] Duration: {duration}s\n")
        log_call_debug("[WEBSOCKET DISCONNECT] Connection closed")
        if (
            agent
            and agent.state != "closed"
            and is_speaking
            and speech_frame_count >= MIN_SPEECH_FRAMES
        ):
            try:
                await utterance_queue.put(bytes(utterance_buffer))
                await asyncio.sleep(0.4)
            except Exception:
                pass

    except RuntimeError as e:
        if agent and agent.state == "closed":
            log_call_debug("[WEBSOCKET] Closed after conversation completion.")
        else:
            log_call_debug(f"[WEBSOCKET RuntimeError] {repr(e)}")

    except Exception as e:
        log_call_debug(f"[WEBSOCKET error] {type(e).__name__}: {repr(e)}")

    finally:
        if opening_tts_task and not opening_tts_task.done():
            opening_tts_task.cancel()
            try:
                await opening_tts_task
            except asyncio.CancelledError:
                pass

        if conversation_task and not conversation_task.done():
            try:
                # Brief grace period to complete current utterance transcription & save
                await asyncio.wait_for(asyncio.shield(conversation_task), timeout=0.8)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                conversation_task.cancel()
                try:
                    await conversation_task
                except asyncio.CancelledError:
                    pass

        if recorder:
            try:
                if agent and getattr(agent, "lead_id", None) and not recorder.lead_id:
                    recorder.lead_id = agent.lead_id
                recorder.finalize()
            except Exception as e:
                log_call_debug(f"[RECORDER ERROR] In finally: {e}")