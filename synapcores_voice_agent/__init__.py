"""synapcores-voice-agent — a reference voice agent where SynapCores is the brain.

The loop:  STT -> brain (recall + route + RAG + GENERATE) -> TTS -> write memory back.

Audio I/O (STT/TTS) is a thin, swappable layer behind a small interface; the
database-backed brain is the star. Telephony (SIP/RTP/full-duplex) is out of
scope here and handed to the separate rust-sip work.
"""

from .client import SynapCoresClient, SynapCoresError
from .brain import VoiceBrain, BrainTurn
from .audio import STT, TTS, Transcript, AudioOut

__all__ = [
    "SynapCoresClient",
    "SynapCoresError",
    "VoiceBrain",
    "BrainTurn",
    "STT",
    "TTS",
    "Transcript",
    "AudioOut",
]

__version__ = "0.1.0"
