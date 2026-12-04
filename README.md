<p align="center"><img src="docs/assets/outvoice-cover.png" width="100%" alt="OutVoice · Local meeting transcription for Windows. Waveforms of the microphone and system audio." /></p>

# OutVoice

Record both sides of a call on Windows. Read it back by speaker, click a timestamp to hear the original audio, and give your AI assistant searchable meeting notes through MCP.

[![Checks](https://github.com/rodcoding123/OutVoice/actions/workflows/checks.yml/badge.svg)](https://github.com/rodcoding123/OutVoice/actions/workflows/checks.yml)
[![License: GPLv3](https://img.shields.io/badge/license-GPLv3-655b86)](LICENSE)

**[Português do Brasil](README.pt-BR.md)** · [Build on Windows](docs/build.md) · [Connect an AI client](docs/mcp.md) · [Model downloads](docs/models.md)

![OutVoice showing the transcript of a fictional product review alongside a populated meeting library.](docs/assets/workspace-pt-BR.png)

| Speakers and group filter | Notes and source passages |
| --- | --- |
| ![Three speaker profiles with audio samples and the library filtered to Product.](docs/assets/vozes-pt-BR.png) | ![Decisions, owners and deadlines in the light theme.](docs/assets/notas-pt-BR.png) |

*Screenshots use fictional meetings in the Brazilian Portuguese desktop interface.*

## From a call to a quote

| During a meeting | After the call | In your AI client |
| --- | --- | --- |
| Record your microphone and the selected Windows audio output on separate tracks, or import an existing recording. | Confirm speaker names, listen to uncertain words and compare the recognition results. Each note links to its source. | Ask who agreed to an action, request the exact quote and timestamp, or prepare a glossary for the next meeting. |

## Run it

**[Download the portable Windows x64 ZIP](https://github.com/rodcoding123/OutVoice/releases/latest).** Extract the entire ZIP and run **OutVoice.exe**. Python is included. On first launch, choose **Instalar todos os modelos** to download the voice models. You can enable optional Liquid summaries during setup or later in **Configurações**.

Use **Windows 10 or 11 x64**, **Python 3.11 x64** with Tk, and the **WebView2 Runtime** for the modern interface. Run these commands in PowerShell. The initial setup downloads dependencies and speech models. Once installed, capture and transcription run locally.

```powershell
git clone https://github.com/rodcoding123/OutVoice.git
cd OutVoice
.\scripts\setup.ps1
.\.venv\Scripts\python.exe .\scripts\fetch-models.py
.\OutVoice.exe
```

Choose **Nova gravação** for a live call or **Importar arquivo** for an existing recording. Pick the same output device you use to hear the call. OutVoice records other sounds routed to that device too. Let participants know before recording.

**Try it without a call.** Run `.\examples\make-demo.ps1` to generate a short conversation using installed Windows speech voices. Import `examples/outvoice-demo.wav`, choose English and open **Notas** to follow the Friday commitment back to its source.

## Ask about a meeting

With an MCP client connected, try *“What deadline did we agree on? Give me the exact quote, speaker and timestamp.”* The server reads the same local SQLite library as the desktop app. A client that uses a remote model can send the passages it retrieves to its own provider. [MCP setup and tool reference](docs/mcp.md)

## Inside the project

| Component | Implementation |
| --- | --- |
| Desktop | C# and WebView2 with HTML, CSS and JavaScript. A Tk interface is available as a fallback. |
| Recording | WASAPI loopback and microphone capture with PyAudioWPatch. Original WAV tracks stay available for playback. |
| Speech | Whisper via faster-whisper, English second-pass review with Parakeet, and speaker diarization with Nemotron or sherpa-onnx. |
| Meeting library | SQLite stores timelines, speaker labels, notes, evidence and glossary corrections. Python serves them over MCP stdio. |

Human corrections can carry a verified technical spelling into future meetings for the same client, project and language. Uncertain speakers and disputed wording stay available for review.

## Contribute and reuse

To run the tests or reproduce an audio issue with a synthetic example, see [Contributing](CONTRIBUTING.md). The original OutVoice code is licensed under **GPL-3.0-only**. The downloader obtains models and third-party components under their respective upstream terms. [License](LICENSE) · [Model sources](docs/models.md)
