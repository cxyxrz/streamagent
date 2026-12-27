import asyncio
import sys
import wave
from array import array
from contextlib import asynccontextmanager

from .providers.base import RATE


def gain(data: bytes, volume: float) -> bytes:
    if volume == 1:
        return data
    samples = array("h", data)
    if sys.byteorder != "little":
        samples.byteswap()
    result = array("h", (round(value * volume) for value in samples))
    if sys.byteorder != "little":
        result.byteswap()
    return result.tobytes()


def devices():
    import sounddevice as sd

    return [
        (i, item["name"])
        for i, item in enumerate(sd.query_devices())
        if item["max_output_channels"]
    ]


class Speaker:
    def __init__(self, device=None):
        self.device = device

    @asynccontextmanager
    async def open(self):
        import sounddevice as sd

        stream = sd.RawOutputStream(
            samplerate=RATE, channels=1, dtype="int16", device=self.device, latency="low"
        )
        try:
            stream.start()

            async def write(data):
                # Never close a PortAudio handle while a worker is using it.
                pending = asyncio.create_task(asyncio.to_thread(stream.write, data))
                try:
                    await asyncio.shield(pending)
                except asyncio.CancelledError:
                    await pending
                    raise

            yield write
            stream.stop()
        finally:
            # close() discards pending buffers if stop() was skipped on cancellation.
            stream.close()


class WaveFile:
    """One output file per utterance. Use with the single-shot CLI only."""

    def __init__(self, path):
        self.path = path

    @asynccontextmanager
    async def open(self):
        with open(self.path, "xb") as file, wave.open(file, "wb") as audio:  # noqa: ASYNC230 - one-shot export
            audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))

            async def write(data):
                audio.writeframesraw(data)

            yield write
