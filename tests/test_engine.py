import asyncio
import tempfile
import unittest
import wave
from contextlib import asynccontextmanager
from pathlib import Path

from app.voice import VoiceEngine
from app.voice.player import WaveFile
from app.voice.providers.base import BLOCK_BYTES, RATE


class Source:
    def __init__(self):
        self.calls = []
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(self, speech):
        self.calls.append(speech)
        if speech.text == "error":
            raise RuntimeError("offline")
        yield b"\x10"
        yield b"\x00" + b"\x00" * (BLOCK_BYTES - 2)
        if speech.text == "wait":
            self.waiting.set()
            await self.release.wait()
        yield b"\x20\x00"


class Output:
    def __init__(self):
        self.blocks = []

    @asynccontextmanager
    async def open(self):
        async def write(block):
            self.blocks.append(block)

        yield write


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.source = Source()
        self.out = Output()
        self.engine = VoiceEngine(self.source, "A", self.out)
        self.addAsyncCleanup(self.engine.close)

    async def wait_stream(self):
        await asyncio.wait_for(self.source.waiting.wait(), 1)

    async def test_stream_and_preempt(self):
        first = await self.engine.speak("wait", cache=True)
        await self.wait_stream()
        self.assertEqual(len(self.out.blocks), 1)
        normal = await self.engine.speak("normal")
        urgent = await self.engine.speak("urgent", 90)
        self.assertEqual(await first, "interrupted")
        self.assertEqual(await urgent, "played")
        self.assertEqual(await normal, "played")
        self.assertEqual([s.text for s in self.source.calls], ["wait", "urgent", "normal"])
        self.source.release.set()
        await (await self.engine.speak("wait", cache=True))
        self.assertEqual(len(self.source.calls), 4)

    async def test_pause_midstream_and_volume(self):
        receipt = await self.engine.speak("wait")
        await self.wait_stream()
        await self.engine.pause()
        self.source.release.set()
        await asyncio.sleep(0)
        self.assertEqual(len(self.out.blocks), 1)
        await self.engine.set_volume(0.5)
        await self.engine.resume()
        self.assertEqual(await receipt, "played")
        self.assertEqual(self.out.blocks[-1], b"\x10\x00")

    async def test_priority_fifo_and_snapshot(self):
        await self.engine.pause()
        normal = await self.engine.speak("one")
        await self.engine.set_speed(1.5)
        await self.engine.set_voice("B")
        await self.engine.speak("two", 80)
        await self.engine.speak("three", 80)
        self.assertFalse(self.source.calls)
        await self.engine.resume()
        await normal
        self.assertEqual(
            [(s.text, s.voice, s.speed) for s in self.source.calls],
            [("two", "B", 1.5), ("three", "B", 1.5), ("one", "A", 1)],
        )

    async def test_interrupt_immediately_and_clear(self):
        current = await self.engine.speak("wait")
        queued = await self.engine.speak("later")
        await self.engine.clear_queue()
        await self.engine.interrupt()
        self.assertEqual(await current, "interrupted")
        self.assertEqual(await queued, "cleared")
        self.assertFalse(self.out.blocks)

    async def test_close_while_paused(self):
        current = await self.engine.speak("wait")
        await self.wait_stream()
        await self.engine.pause()
        await self.engine.close()
        self.assertEqual(await current, "interrupted")
        with self.assertRaises(RuntimeError):
            await self.engine.speak("later")

    async def test_recover_provider_error(self):
        failed = await self.engine.speak("error")
        ok = await self.engine.speak("next")
        with self.assertRaisesRegex(RuntimeError, "offline"):
            await failed
        self.assertEqual(await ok, "played")

    async def test_cache_opt_in_and_isolation(self):
        for use_cache in (True, True, False):
            await (await self.engine.speak("hello", cache=use_cache))
        await self.engine.set_voice("B")
        await (await self.engine.speak("hello", cache=True))
        await self.engine.set_speed(1.1)
        await (await self.engine.speak("hello", cache=True))
        self.assertEqual(len(self.source.calls), 4)

    async def test_bounded_queue(self):
        await self.engine.pause()
        jobs = [await self.engine.speak(str(i)) for i in range(32)]
        with self.assertRaises(asyncio.QueueFull):
            await self.engine.speak("extra")
        await self.engine.speak("urgent", 100)
        self.assertEqual(await jobs[-1], "cleared")

    async def test_validation(self):
        for invalid in (
            self.engine.speak(" "),
            self.engine.set_speed(0),
            self.engine.set_volume(2),
            self.engine.set_voice(""),
        ):
            with self.assertRaises(ValueError):
                await invalid

    async def test_wav_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.wav"
            self.engine.output = WaveFile(path)
            await (await self.engine.speak("hello"))
            with wave.open(str(path)) as audio:
                self.assertEqual(audio.getparams()[:4], (1, 2, RATE, BLOCK_BYTES // 2 + 1))
                self.assertEqual(audio.readframes(1), b"\x10\x00")
            with self.assertRaises(FileExistsError):
                await (await self.engine.speak("hello"))
