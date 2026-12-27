import json
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

from app.voice.providers.base import Speech
from app.voice.providers.cosyvoice import CosyVoice


class Socket:
    def __init__(self, *events):
        self.events = iter(events)
        self.sent = []

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        event = next(self.events)
        if isinstance(event, Exception):
            raise event
        if isinstance(event, bytes):
            return event
        return json.dumps(
            {
                "header": {
                    "task_id": self.sent[0]["header"]["task_id"],
                    "event": event,
                    "error_code": "InvalidVoice",
                }
            }
        )


class CloudTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.provider = CosyVoice("test", "ws-test")
        self.speech = Speech("你好", "longanyang", 1.2)

    def sockets(self, *connections):
        available = iter(connections)

        @asynccontextmanager
        async def connect(url, **options):
            self.assertEqual(url, "wss://ws-test.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference")
            self.assertEqual(options["additional_headers"]["Authorization"], "Bearer test")
            yield next(available)

        return patch("app.voice.providers.cosyvoice.connect", connect)

    async def test_protocol(self):
        ws = Socket("task-started", "result-generated", b"12", b"34", "task-finished")
        with self.sockets(ws):
            self.assertEqual([b async for b in self.provider.stream(self.speech)], [b"12", b"34"])
        self.assertEqual(
            [s["header"]["action"] for s in ws.sent], ["run-task", "continue-task", "finish-task"]
        )
        self.assertEqual(len({s["header"]["task_id"] for s in ws.sent}), 1)
        params = ws.sent[0]["payload"]["parameters"]
        self.assertEqual(
            (params["format"], params["sample_rate"], params["rate"]), ("pcm", 24000, 1.2)
        )
        self.assertEqual(ws.sent[1]["payload"]["input"]["text"], "你好")

    async def test_retry_before_audio(self):
        failed = Socket(OSError("connection lost"))
        success = Socket("task-started", b"12", "task-finished")
        with self.sockets(failed, success):
            self.assertEqual([b async for b in self.provider.stream(self.speech)], [b"12"])
        self.assertNotEqual(
            failed.sent[0]["header"]["task_id"], success.sent[0]["header"]["task_id"]
        )

    async def test_no_replay_on_disconnect(self):
        with self.sockets(Socket("task-started", b"12", OSError("lost"))):
            stream = self.provider.stream(self.speech)
            self.assertEqual(await anext(stream), b"12")
            with self.assertRaisesRegex(OSError, "lost"):
                await anext(stream)

    async def test_provider_rejection(self):
        with (
            self.sockets(Socket("task-failed")),
            self.assertRaisesRegex(RuntimeError, "InvalidVoice"),
        ):
            await anext(self.provider.stream(self.speech))

    def test_invalid_config(self):
        with self.assertRaises(ValueError):
            CosyVoice("")
        with self.assertRaises(ValueError):
            CosyVoice("test", "example.org/")
