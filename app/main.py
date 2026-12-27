import argparse
import asyncio
import os
import sys

from .voice import VoiceEngine
from .voice.player import Speaker, WaveFile, devices
from .voice.providers.cosyvoice import CosyVoice
from .voice.providers.macos import MacVoice


def build_engine(args):
    if args.provider == "local":
        if sys.platform != "darwin":
            raise ValueError("本地试听仅支持 macOS，其他平台请指定 --provider cloud")
        provider = MacVoice()
        voice = args.voice or "Tingting"
    else:
        if args.model == "cosyvoice-v3.5-flash" and not args.voice:
            raise ValueError("v3.5 需要 --voice 指定已创建的音色 ID")
        provider = CosyVoice(
            os.getenv("DASHSCOPE_API_KEY", ""), os.getenv("DASHSCOPE_WORKSPACE_ID", ""), args.model
        )
        voice = args.voice or "longanyang"
    output = WaveFile(args.wav) if args.wav else Speaker(args.device)
    return VoiceEngine(provider, voice, output)


def report(receipt):
    if receipt.cancelled():
        return
    if error := receipt.exception():
        print(f"播报失败 {error}", file=sys.stderr)
    else:
        print({"played": "已播完", "cleared": "已移除", "interrupted": "已打断"}[receipt.result()])


async def interactive(engine):
    print("输入文字回车播报，! 开头立即插播，+ 开头允许缓存静态短句")
    print("/pause 暂停  /resume 恢复  /stop 全停  /skip 跳过  /clear 清队列")
    print("/voice 音色  /speed 语速  /volume 音量  /quit 退出")
    commands = {
        "/pause": engine.pause,
        "/resume": engine.resume,
        "/skip": engine.interrupt,
        "/clear": engine.clear_queue,
    }
    while True:
        try:
            line = (await asyncio.to_thread(input)).strip()
            if line == "/quit":
                return
            if not line:
                continue
            command, _, value = line.partition(" ")
            if line in commands:
                await commands[line]()
            elif line == "/stop":
                await engine.clear_queue()
                await engine.interrupt()
            elif command == "/voice":
                await engine.set_voice(value.strip())
            elif command == "/speed":
                await engine.set_speed(float(value))
            elif command == "/volume":
                await engine.set_volume(float(value))
            elif line.startswith("/"):
                print("未知指令")
            else:
                text = line[1:] if line.startswith(("!", "+")) else line
                receipt = await engine.speak(
                    text, 90 if line.startswith("!") else 50, cache=line.startswith("+")
                )
                receipt.add_done_callback(report)
        except EOFError:
            return
        except (ValueError, asyncio.QueueFull) as error:
            print(error, file=sys.stderr)


async def run(args):
    if args.devices:
        for index, name in devices():
            print(index, name)
        return
    engine = build_engine(args)
    try:
        await engine.set_speed(args.speed)
        await engine.set_volume(args.volume)
        if args.text is None:
            await interactive(engine)
        else:
            receipt = await engine.speak(args.text)
            await receipt
            if args.wav:
                print(f"已导出 {args.wav}")
    finally:
        await engine.close()


def main():
    parser = argparse.ArgumentParser(description="StreamAgent 语音播报引擎")
    parser.add_argument("text", nargs="?", help="留空进入交互模式")
    parser.add_argument("--provider", choices=["local", "cloud"], default="local")
    parser.add_argument(
        "--model",
        choices=["cosyvoice-v3-flash", "cosyvoice-v3.5-flash"],
        default="cosyvoice-v3-flash",
    )
    parser.add_argument("--voice", help="macOS 音色名或百炼音色 ID")
    parser.add_argument("--speed", type=float, default=1.0, help="0.5 到 2")
    parser.add_argument("--volume", type=float, default=1.0, help="0 到 1")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--devices", action="store_true", help="列出输出设备")
    output.add_argument("--device", type=int, help="音频设备编号")
    output.add_argument("--wav", help="导出为新 WAV 文件，不播放")
    args = parser.parse_args()
    if args.wav and args.text is None:
        parser.error("--wav 需要一条播报文字")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    except Exception as error:  # noqa: BLE001 - CLI boundary for third-party device errors
        parser.exit(1, f"运行失败 {type(error).__name__} {error}\n")


if __name__ == "__main__":
    main()
