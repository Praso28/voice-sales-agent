"""High-fidelity Neural Text-to-Speech service for local voice simulation.

Provides free, zero-cost real-time speech synthesis using Microsoft Neural voices:
- English (India): en-IN-NeerjaNeural (warm, confident female consultant)
- Telugu: te-IN-ShrutiNeural (native fluent Telugu female voice)
- Hindi: hi-IN-SwaraNeural (natural conversational Hindi female voice)
"""

import asyncio
import base64
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

# Voice mapping based on detected language script
VOICE_MAP = {
    "telugu": "te-IN-ShrutiNeural",
    "hindi": "hi-IN-SwaraNeural",
    "english": "en-IN-NeerjaNeural",
}


def detect_language_script(text: str) -> str:
    """Detects whether text contains Telugu or Devanagari script, defaulting to English."""
    # Telugu Unicode block: U+0C00 to U+0C7F
    if re.search(r'[\u0C00-\u0C7F]', text):
        return "telugu"
    # Devanagari (Hindi) Unicode block: U+0900 to U+097F
    if re.search(r'[\u0900-\u097F]', text):
        return "hindi"
    return "english"


async def synthesize_speech_base64(text: str, voice: Optional[str] = None) -> str:
    """Synthesizes text into MP3 audio and returns as a base64 encoded data URI."""
    try:
        import edge_tts

        # Clean formatting or markdown if any slipped through
        clean_text = re.sub(r'[*_#`]', '', text).strip()
        if not clean_text:
            return ""

        if not voice:
            lang = detect_language_script(clean_text)
            selected_voice = VOICE_MAP.get(lang, "en-IN-NeerjaNeural")
        else:
            selected_voice = voice

        communicate = edge_tts.Communicate(clean_text, selected_voice)
        audio_chunks = []

        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_chunks.append(chunk["data"])

        audio_bytes = b"".join(audio_chunks)
        encoded = base64.b64encode(audio_bytes).decode("utf-8")
        return f"data:audio/mp3;base64,{encoded}"
    except Exception as e:
        logger.warning(f"TTS synthesis warning: {e}")
        return ""
