import asyncio
import heapq
import itertools
from collections import OrderedDict
from contextlib import aclosing

from .player import Speaker, gain
from .providers.base import (
    BLOCK_BYTES,
    Provider,
    Speech,
    validate_speed,
    validate_voice,
)


class VoiceEngine:
    """One provider and one output per room. All commands run on one event loop."""

    def __init__(self, provider: Provider, voice: str, output=None, *, cache_bytes=8 * 1024**2):
        self.provider = provider
        self.output = output if output is not None else Speaker()
        self._voice = validate_voice(voice)
        self._speed = 1.0
        self._volume = 1.0
        self._ready = asyncio.Event()
        self._ready.set()
        self._queue = []
        self._serial = itertools.count()
        self._active = None
        self._priority = 0
        self._cache = OrderedDict()
        self._budget = cache_bytes
        self._closed = False

    async def set_voice(self, voice):
        self._voice = validate_voice(voice)

    async def set_speed(self, speed):
        self._speed = validate_speed(speed)

    async def set_volume(self, volume):
        if not 0 <= volume <= 1:
            raise ValueError("音量范围为 0 到 1")
        self._volume = volume

    async def speak(self, text: str, priority=50, *, cache=False) -> asyncio.Future:
        """Enqueue immediately. Await the returned receipt for completion or failure."""
        if self._closed:
            raise RuntimeError("语音引擎已关闭")
        if not isinstance(priority, int) or not 0 <= priority <= 100:
            raise ValueError("优先级范围为 0 到 100")
        speech = Speech(text.strip(), self._voice, self._speed)
        receipt = asyncio.get_running_loop().create_future()
        entry = (-priority, next(self._serial), speech, cache, receipt)
        if len(self._queue) >= 32:
            worst = max(self._queue)
            if entry >= worst:
                raise asyncio.QueueFull("播报队列已满")
            self._queue.remove(worst)
            heapq.heapify(self._queue)
            if not worst[-1].done():
                worst[-1].set_result("cleared")
        heapq.heappush(self._queue, entry)
        if self._active and priority > self._priority:
            self._cancel()
        self._schedule()
        return receipt

    def _schedule(self):
        if self._active or not self._queue or not self._ready.is_set() or self._closed:
            return
        rank, _, speech, cache, receipt = heapq.heappop(self._queue)
        self._priority = -rank
        self._active = asyncio.create_task(self._play(speech, cache))

        def finished(task):
            self._active = None
            error = None if task.cancelled() else task.exception()
            if not receipt.done():
                if error:
                    receipt.set_exception(error)
                else:
                    receipt.set_result("interrupted" if task.cancelled() else "played")
            self._schedule()

        self._active.add_done_callback(finished)

    def _cancel(self):
        if self._active and not self._active.cancelling():
            self._active.cancel()

    async def interrupt(self):
        current = self._active
        if current:
            self._cancel()
            await asyncio.wait([current])

    async def pause(self):
        self._ready.clear()

    async def resume(self):
        self._ready.set()
        self._schedule()

    async def clear_queue(self):
        while self._queue:
            receipt = heapq.heappop(self._queue)[-1]
            if not receipt.done():
                receipt.set_result("cleared")

    async def close(self):
        self._closed = True
        await self.clear_queue()
        await self.interrupt()
        self._cache.clear()

    async def _chunks(self, speech, cache):
        if cache and speech in self._cache:
            self._cache.move_to_end(speech)
            yield self._cache[speech]
            return
        collected = bytearray() if cache else None
        async with aclosing(self.provider.stream(speech)) as source:
            async for chunk in source:
                if collected is not None:
                    if len(collected) + len(chunk) <= self._budget:
                        collected.extend(chunk)
                    else:
                        collected = None
                yield chunk
        if collected and len(collected) % 2 == 0:
            self._cache[speech] = bytes(collected)
            while sum(map(len, self._cache.values())) > self._budget:
                self._cache.popitem(last=False)

    async def _play(self, speech, cache):
        async with aclosing(self._chunks(speech, cache)) as chunks:
            first = await anext(chunks, None)
            if not first:
                raise RuntimeError("未收到合成音频")
            await self._ready.wait()
            async with self.output.open() as write:
                chunk = first
                remainder = b""
                while chunk is not None:
                    data = remainder + chunk
                    end = len(data) - len(data) % 2
                    remainder = data[end:]
                    for offset in range(0, end, BLOCK_BYTES):
                        await self._ready.wait()
                        block = data[offset : min(offset + BLOCK_BYTES, end)]
                        await write(gain(block, self._volume))
                    chunk = await anext(chunks, None)
                if remainder:
                    raise RuntimeError("收到不完整的 PCM 采样")
