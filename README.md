<p align="center"><img src="docs/assets/outvoice-cover.png" width="100%" alt="OutVoice · Local meeting transcription for Windows. Waveforms of the microphone and system audio." /></p>

<h1 align="center">OutVoice</h1>

<p align="center">
  <b>Your calls stay on your machine. Every note points back to who said it.</b><br>
  Record both sides of a call on Windows, read it back by speaker, click a timestamp to hear the original audio,<br>
  and let your AI assistant search your meetings through MCP.
</p>

<p align="center">
  <a href="https://github.com/rodcoding123/OutVoice/releases/latest"><img src="https://img.shields.io/github/v/release/rodcoding123/OutVoice?label=download&color=ff5a1f" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0b0b0c" alt="Windows 10 or 11 x64">
  <img src="https://img.shields.io/badge/runs-100%25%20local-0b0b0c" alt="Runs locally">
  <img src="https://img.shields.io/badge/MCP-server-0b0b0c" alt="MCP server">
  <a href="https://github.com/rodcoding123/OutVoice/actions/workflows/checks.yml"><img src="https://github.com/rodcoding123/OutVoice/actions/workflows/checks.yml/badge.svg" alt="Checks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-655b86" alt="License: GPL-3.0"></a>
</p>

<p align="center">
  <a href="https://github.com/rodcoding123/OutVoice/releases/latest"><b>Download for Windows</b></a> ·
  <a href="README.pt-BR.md">Português do Brasil</a> ·
  <a href="docs/build.md">Build on Windows</a> ·
  <a href="docs/mcp.md">Connect an AI client</a> ·
  <a href="docs/models.md">Model downloads</a>
</p>

<br>

![OutVoice showing the transcript of a fictional product review alongside a populated meeting library.](docs/assets/workspace-pt-BR.png)

| Speakers and group filter | Notes and source passages |
| --- | --- |
| ![Three speaker profiles with audio samples and the library filtered to Product.](docs/assets/vozes-pt-BR.png) | ![Decisions, owners and deadlines in the light theme.](docs/assets/notas-pt-BR.png) |

<sub><i>Screenshots use fictional meetings in the Brazilian Portuguese desktop interface.</i></sub>

## Why OutVoice

A summary is an opinion. A recording is evidence.

| | A typical cloud notetaker | OutVoice |
| --- | --- | --- |
| **Where your audio goes** | Uploaded to the vendor's servers | Stays on your computer. Capture and transcription run locally. |
| **What you get after the call** | A summary you're asked to trust | Notes that each link to the exact passage, speaker and timestamp |
| **Checking a quote** | Search the text and hope | Click the time and hear the original audio |
| **Your AI assistant** | Locked inside the vendor's app | Any MCP client can query your local meeting library |
| **Price** | Monthly subscription | Free and open source (GPL-3.0) |

## From a call to a quote

| 🎙️ During a meeting | 🔎 After the call | 🤖 In your AI client |
| --- | --- | --- |
| Record your microphone and the selected Windows audio output on separate tracks, or import an existing recording. | Confirm speaker names, listen to uncertain words and compare the recognition results. Each note links to its source. | Ask who agreed to an action, request the exact quote and timestamp, or prepare a glossary for the next meeting. |

## Run it

The local build includes a **Help me answer** prototype. Sign in to the Codex or Claude Code CLI and select a saved local session with the meeting context. Enter the session ID before the question and wait for the provider to be ready. For long Claude Code sessions, you can enable **Warm up the Claude Code context**. This makes an AI request using the selected session before the question. Enable live transcription during recording, then click **Generate suggestion** after a question. You can also choose a replay timestamp in an already processed meeting. Each request reads up to 55 seconds of transcript over MCP and passes it to a temporary fork of the selected session. The suggestion appears in OutVoice.

In **Settings → Assistant links**, save a provider and session for a client or project. OutVoice prefers the project link from the active briefing and falls back to the same client's general link. When recording starts, OutVoice prepares the linked session and live transcription in the background. You can also choose a saved link in the recording setup. Claude Code context warmup is optional for each link.

**[⬇ Download the portable Windows x64 ZIP](https://github.com/rodcoding123/OutVoice/releases/latest).** Extract the entire ZIP and run **OutVoice.exe**. Python is included. On first launch, choose **Instalar todos os modelos** to download the voice models. You can enable optional Liquid summaries during setup or later in **Configurações**.

<details>
<summary><b>Run from source</b></summary>
<br>

Use **Windows 10 or 11 x64**, **Python 3.11 x64** with Tk, and the **WebView2 Runtime** for the modern interface. Run these commands in PowerShell. The initial setup downloads dependencies and speech models. Once installed, capture and transcription run locally.

```powershell
git clone https://github.com/rodcoding123/OutVoice.git
cd OutVoice
.\scripts\setup.ps1
.\.venv\Scripts\python.exe .\scripts\fetch-models.py
.\OutVoice.exe
```

</details>

Choose **Nova gravação** for a live call or **Importar arquivo** for an existing recording. Pick the same output device you use to hear the call. OutVoice records other sounds routed to that device too.

> [!IMPORTANT]
> Let participants know before you record. Consent isn't a feature, it's manners.

**Try it without a call.** Run `.\examples\make-demo.ps1` to generate a short conversation using installed Windows speech voices. Import `examples/outvoice-demo.wav`, choose English and open **Notas** to follow the Friday commitment back to its source.

## Ask about a meeting

With an MCP client connected, try:

> *“What deadline did we agree on? Give me the exact quote, speaker and timestamp.”*

The server reads the same local SQLite library as the desktop app. A client that uses a remote model can send the passages it retrieves to its own provider. [MCP setup and tool reference →](docs/mcp.md)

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

<br>

<p align="center">
  <sub>Built on the <a href="https://outfight.studio">Outfight</a> line by <a href="https://www.linkedin.com/in/rodrigospecter/">Rodrigo Specter</a>.</sub>
</p>
