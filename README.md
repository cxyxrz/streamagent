# StreamAgent · 语音引擎

第一阶段原型。输入中文即可试听、插播或导出 WAV。macOS 可直接使用系统语音。云端模式支持通过百炼 WebSocket 边合成边播放。当前只有本机命令行和 Python 接口，尚未接入直播平台、DeepSeek 或麦克风。

## 在 Mac 上运行

需要 Python 3.11 或更高版本。在项目根目录运行以下命令。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.main "你好，我是语音助播。"
python -m app.main
```

本地模式调用系统的 `say`，整句合成完再播，默认使用 Tingting。用 `say -v '?'` 查看可用音色。若系统未安装所需声音，请先在系统设置中下载。使用系统声音公开播出前请核对授权范围。

以下命令可以分别列出输出设备、指定设备、导出单声道 24 kHz 16 位 WAV。将示例中的设备编号换成本机列表中的编号。导出不会播放或覆盖已有文件。

```sh
python -m app.main --devices
python -m app.main --device 1 --volume 0.6 --speed 1.1 "测试音量"
python -m app.main --wav preview.wav "这是一段试听音频"
```

## 交互控制

不传文字时进入交互模式。每条输入按回车确认。

| 输入 | 效果 |
| --- | --- |
| 普通文字 | 加入队列，同优先级按提交顺序播放 |
| `!重点回复` | 优先级 90，打断优先级较低的当前任务，被打断的句子不续播 |
| `+固定欢迎语` | 允许复用该静态语句的完整音频，默认关闭缓存 |
| `/pause` 和 `/resume` | 暂停和继续输出，设备已缓冲的少量声音可能仍会播出 |
| `/skip` 和 `/clear` | 分别跳过当前句、移除等待中的句子 |
| `/stop` | 打断当前句并清空队列，不改变暂停状态 |
| `/voice Tingting` 和 `/speed 1.1` | 设置之后提交的任务，语速范围 0.5 到 2 |
| `/volume 0.5` | 调整软件音量，0 静音，1 原始音量 |
| `/quit` | 停止并退出 |

## 使用百炼云端合成

Windows PowerShell 用 `py -3 -m venv .venv` 创建环境，执行 `.venv\Scripts\Activate.ps1` 后用上方 pip 命令安装依赖。在终端环境变量中配置北京地域的 `DASHSCOPE_API_KEY`，可选配置 `DASHSCOPE_WORKSPACE_ID` 使用业务空间域名。程序不会自动读取 .env 文件。请勿将密钥写进代码或提交到仓库。

```sh
python -m app.main --provider cloud --voice longanyang "正在测试流式语音"
python -m app.main --provider cloud --voice longanhuan_v3
python -m app.main --provider cloud --model cosyvoice-v3.5-flash --voice YOUR_VOICE_ID "你好"
```

云端模式会发送文本及音色设置并可能产生费用。默认模型为 cosyvoice-v3-flash。v3.5 需要与模型匹配的已授权定制音色 ID。参阅[音色列表](https://help.aliyun.com/zh/model-studio/cosyvoice-voice-list)和[WebSocket 协议](https://help.aliyun.com/zh/model-studio/cosyvoice-websocket-api)。

## 作为模块调用

```python
import asyncio
from app.voice import VoiceEngine
from app.voice.providers.macos import MacVoice

async def main():
    engine = VoiceEngine(MacVoice(), "Tingting")
    try:
        receipt = await engine.speak("欢迎来到直播间", priority=50, cache=True)
        print(await receipt)
    finally:
        await engine.close()

asyncio.run(main())
```

每个实例使用一个合成服务和一条输出音轨。提交后立即获得回执，等待回执会得到 played、interrupted、cleared 或合成异常。队列最多等待 32 条，满时更高优先级可替换最低优先级末条，其他新请求抛出 asyncio.QueueFull。缓存仅在内存中保存，默认上限 8 MiB，按文本、音色、语速区分，退出时释放。勿缓存实时价格和隐私信息。

收到首段音频前遇到连接中断或超时，最多重试一次。开始接收音频后断线会报告失败，避免重复播报。暂停只控制本机播放，长时间暂停可能遇到云端连接超时。输出设备须支持 24 kHz 单声道。原型直接从本地环境读取密钥，分发客户端前应迁移到受控服务端。

## 测试

```sh
python -m unittest discover -v
```

测试使用模拟语音源、内存输出和模拟 WebSocket，不需要声卡、密钥或网络。真实账号、目标设备、长时间运行及延迟需要另行验证。
