import asyncio
import tempfile
import wave
from pathlib import Path

from .base import RATE, Speech


class MacVoice:
    """Local preview. macOS finalizes the entire WAV before playback."""

    async def stream(self, speech: Speech):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "speech.wav"
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/say",
                "-v",
                speech.voice,
                "-r",
                str(round(180 * speech.speed)),
                "-o",
                str(path),
                "--file-format=WAVE",
                f"--data-format=LEI16@{RATE}",
                "--",
                speech.text,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                async with asyncio.timeout(30):
                    _, error = await process.communicate()
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            if process.returncode:
                raise RuntimeError(error.decode(errors="replace") or "macOS 语音合成失败")
            with wave.open(str(path), "rb") as audio:
                if audio.getparams()[:3] != (1, 2, RATE) or not audio.getnframes():
                    raise RuntimeError("系统未生成有效音频，请检查音色和系统语音权限")
                while chunk := audio.readframes(4096):
                    yield chunk
