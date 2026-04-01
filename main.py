from fastapi import FastAPI, WebSocket, WebSocketDisconnect
import asyncio
import time
import json

from stt import DeepgramSTT
from tts import DeepgramTTS
from llm import stream_llm_response

app = FastAPI()

class LatencyTracker:
    def __init__(self):
        self.reset()

    def reset(self):
        self.T0 = None
        self.T1 = None
        self.T2 = None
        self.T3 = None
        self.T4 = None
        self.T5 = None

    def log(self):
        print("\n⏱ Latency Breakdown:")
        print(f"T0 (transcript): {self.T0}")
        print(f"T1 (LLM request): {self.T1}")
        print(f"T2 (first token): {self.T2}")
        print(f"T3 (TTS start): {self.T3}")
        print(f"T4 (first audio): {self.T4}")
        print(f"T5 (playback): {self.T5}")

        if self.T0 and self.T5:
            print(f"\n🔥 Total Latency: {self.T5 - self.T0:.3f} sec\n")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    print("🔌 Client connected")

    tracker = LatencyTracker()
    
    # 🚨 CONVERSATIONAL LOCK: Prevents the AI from interrupting itself
    is_processing = False 

    async def handle_audio_chunk(audio_chunk):
        if tracker.T4 is None:
            tracker.T4 = time.time()
            print("🔊 First TTS audio received")

        if tracker.T5 is None:
            tracker.T5 = time.time()
            if tracker.T0:
                try:
                    await ws.send_json({
                        "type": "latency_breakdown",
                        "t0": tracker.T0,
                        "t1": tracker.T1,
                        "t2": tracker.T2,
                        "t3": tracker.T3,
                        "t4": tracker.T4,
                        "t5": tracker.T5,
                        "total": tracker.T5 - tracker.T0
                    })
                except Exception as e:
                    print(f"⚠️ Failed to send latency breakdown: {e}")

        try:
            await ws.send_bytes(audio_chunk)
        except Exception as e:
            print(f"⚠️ WebSocket closed (audio send): {e}")

    tts = DeepgramTTS(handle_audio_chunk)

    async def handle_llm(user_text):
        nonlocal is_processing
        is_processing = True # 🔒 Lock the pipeline so it stops listening

        tracker.T1 = time.time()
        buffer = ""
        full_response = ""
        first_token = True

        async def on_token(token):
            nonlocal buffer, full_response, first_token
            full_response += token

            if first_token:
                tracker.T2 = time.time()
                print("⚡ First LLM token")
                first_token = False

            buffer += token

            # Optimized chunking for better voice prosody
            if token.endswith((".", "?", "!", ",", ";", ":", "\n")):
                if tracker.T3 is None:
                    tracker.T3 = time.time()
                    print("🗣 TTS started")

                await tts.send_text(buffer, flush=True)
                buffer = ""

        # Send text to the LLM
        await stream_llm_response(user_text, on_token)

        # Flush any remaining words
        if buffer:
            await tts.send_text(buffer, flush=True)

        try:
            await ws.send_json({
                "type": "response",
                "text": full_response
            })
        except Exception as e:
            print(f"⚠️ WebSocket closed (response send): {e}")

        # 🔓 Unlock the pipeline after a brief pause to prevent echo loops
        await asyncio.sleep(1)
        is_processing = False

    async def handle_transcript(transcript):
        nonlocal is_processing

        # 🚨 Ignore the microphone if the AI is already thinking or talking
        if is_processing:
            return

        # 🚨 Ignore empty or accidental background noise
        if not transcript or len(transcript.strip()) < 2:
            return

        print("📝 Final transcript:", transcript)

        tracker.reset()
        tracker.T0 = time.time()

        try:
            await ws.send_json({
                "type": "transcript",
                "text": transcript
            })
        except Exception as e:
            print(f"⚠️ WebSocket closed (transcript send): {e}")

        await handle_llm(transcript)
        tracker.log()

    stt = DeepgramSTT(handle_transcript)
    
    await asyncio.gather(
        tts.connect(),
        stt.connect()
    )

    try:
        while True:
            message = await ws.receive()
            
            if "bytes" in message:
                await stt.send_audio(message["bytes"])
            elif "text" in message:
                try:
                    data = json.loads(message["text"])
                    if data.get("type") == "text_input":
                        user_text = data["text"]
                        print(f"⌨️ Received typed text: {user_text}")
                        
                        # Bypass STT and go straight to LLM
                        if not is_processing:
                            tracker.reset()
                            tracker.T0 = time.time()
                            await handle_llm(user_text)
                            tracker.log()
                except Exception as e:
                    print(f"⚠️ Failed to process text input: {e}")

    except WebSocketDisconnect:
        print("🔌 Client disconnected naturally")
    except Exception as e:
        print(f"🔌 Connection closed with error: {e}")