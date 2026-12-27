import asyncio
import json
import re
import uuid

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from .base import RATE, Speech


class CosyVoice:
    def __init__(self, key: str, workspace: str = "", model: str = "cosyvoice-v3-flash"):
        if not key.strip():
            raise ValueError("请设置 DASHSCOPE_API_KEY")
        if workspace and not re.fullmatch(r"[A-Za-z0-9-]+", workspace):
            raise ValueError("无效的 DASHSCOPE_WORKSPACE_ID")
        host = (
            f"{workspace}.cn-beijing.maas.aliyuncs.com" if workspace else "dashscope.aliyuncs.com"
        )
        self.url = f"wss://{host}/api-ws/v1/inference"
        self.key = key.strip()
        self.model = model

    async def stream(self, speech: Speech):
        # A second attempt after playback starts would repeat the first words.
        received = False
        for attempt in range(2):
            try:
                async with connect(
                    self.url,
                    additional_headers={"Authorization": f"Bearer {self.key}"},
                    open_timeout=6,
                    close_timeout=0.5,
                ) as ws:
                    async for chunk in self._synthesize(ws, speech):
                        received = True
                        yield chunk
                return
            except (ConnectionClosed, OSError):
                if received or attempt:
                    raise
                await asyncio.sleep(0.25)

    async def _synthesize(self, ws, speech):
        task_id = uuid.uuid4().hex

        async def send(action, payload):
            header = {"action": action, "task_id": task_id, "streaming": "duplex"}
            await asyncio.wait_for(ws.send(json.dumps({"header": header, "payload": payload})), 5)

        await send(
            "run-task",
            {
                "task_group": "audio",
                "task": "tts",
                "function": "SpeechSynthesizer",
                "model": self.model,
                "input": {},
                "parameters": {
                    "text_type": "PlainText",
                    "voice": speech.voice,
                    "format": "pcm",
                    "sample_rate": RATE,
                    "rate": speech.speed,
                    "enable_ssml": False,
                },
            },
        )
        started = False
        while True:
            message = await asyncio.wait_for(ws.recv(), 12)
            if isinstance(message, bytes):
                if not started:
                    raise RuntimeError("合成任务启动前收到音频")
                if message:
                    yield message
                continue
            header = json.loads(message)["header"]
            if header["task_id"] != task_id:
                raise RuntimeError("语音任务 ID 不匹配")
            event = header["event"]
            if event == "task-started" and not started:
                started = True
                await send("continue-task", {"input": {"text": speech.text}})
                await send("finish-task", {"input": {}})
            elif event == "task-finished":
                return
            elif event == "task-failed":
                raise RuntimeError(
                    f"语音合成失败 {header.get('error_code')} {header.get('error_message')}"
                )
