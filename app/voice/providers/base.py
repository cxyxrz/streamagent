from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Protocol

RATE = 24000
BLOCK_BYTES = RATE // 50 * 2  # 20 ms, mono signed 16-bit little endian


@dataclass(frozen=True)
class Speech:
    text: str
    voice: str
    speed: float = 1.0

    def __post_init__(self):
        if not self.text.strip() or len(self.text) > 500:
            raise ValueError("请输入 1 到 500 个字符")
        validate_voice(self.voice)
        validate_speed(self.speed)


def validate_voice(voice):
    if not voice.strip():
        raise ValueError("音色不能为空")
    return voice


def validate_speed(speed):
    if not 0.5 <= speed <= 2:
        raise ValueError("语速范围为 0.5 到 2")
    return speed


class Provider(Protocol):
    def stream(self, speech: Speech) -> AsyncGenerator[bytes, None]:
        """Yield mono PCM16LE at RATE Hz."""
        ...
