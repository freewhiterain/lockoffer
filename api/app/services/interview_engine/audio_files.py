"""Shared recording constraints for upload and background transcription."""

import asyncio
from pathlib import PurePosixPath

from app.core.config import get_settings
from app.providers.storage import StorageProvider

MAX_AUDIO_BYTES = 150 * 1024 * 1024
AUDIO_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".webm": "audio/webm",
}
SUPPORTED_AUDIO_EXTENSIONS = frozenset(AUDIO_TYPES)


async def read_audio(storage: StorageProvider, key: str) -> tuple[str, bytes]:
    extension = PurePosixPath(key).suffix.lower()
    if extension not in SUPPORTED_AUDIO_EXTENSIONS:
        raise ValueError("stored audio format is unsupported")
    audio = await storage.get(key)
    if not audio or len(audio) > MAX_AUDIO_BYTES or not valid_audio_signature(extension, audio):
        raise ValueError("stored audio failed format or size validation")
    return extension, audio


def valid_audio_signature(extension: str, content: bytes) -> bool:
    if extension == ".mp3":
        return content.startswith(b"ID3") or (
            len(content) >= 2 and content[0] == 0xFF and content[1] & 0xE0 == 0xE0
        )
    if extension == ".m4a":
        return len(content) >= 12 and content[4:8] == b"ftyp"
    if extension == ".wav":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WAVE"
    if extension == ".ogg":
        return content.startswith(b"OggS")
    if extension == ".webm":
        return content.startswith(b"\x1a\x45\xdf\xa3")
    return False


async def probe_duration_seconds(audio: bytes) -> float | None:
    if get_settings().speech_provider == "mock":
        return None
    process = None
    try:
        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            "-i",
            "pipe:0",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        output, _ = await asyncio.wait_for(process.communicate(audio), timeout=10)
        duration = float(output.decode("ascii", errors="ignore").strip())
        return duration if duration > 0 else None
    except (OSError, ValueError, TimeoutError):
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        return None
