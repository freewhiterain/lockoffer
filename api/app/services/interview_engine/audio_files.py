"""Shared recording constraints for upload and background transcription."""

import asyncio

from app.core.config import get_settings

MAX_AUDIO_BYTES = 150 * 1024 * 1024
SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".ogg", ".webm"}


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
