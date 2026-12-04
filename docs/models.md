# Models and native speech runtime

On Windows, open **Configurações** or use the first-launch setup to see each model, its disk footprint, the remaining download, and the free space needed during installation. The desktop action runs the same verified installer shown below.

Run these commands from the checkout after following the [Windows build guide](build.md). The downloader also works with a standalone Python 3.11 interpreter. The installer fetches the speech assets directly from their publishers and saves them in `modelos/`. Plan for a 2.27 GB download and about 3 GB of free space for a fresh install, including temporary archives. After setup, transcription and speaker processing run locally.

```powershell
.\.venv\Scripts\python.exe .\scripts\fetch-models.py
.\.venv\Scripts\python.exe .\scripts\fetch-models.py --verify-only
```

| Bundle | Used for | Download |
| --- | --- | ---: |
| `core` | Whisper large-v3-turbo transcription, pyannote fallback segmentation and TitaNet-S speaker embeddings | 1.67 GB |
| `english` | An independent Parakeet reading for selected English passages | 482 MB |
| `nemotron` | The preferred speaker-turn and overlapping-speech detector, with its Windows x64 CPU runner | 116 MB |

The default installs all three. Install `core` for transcription with fallback speaker separation. Add `english` for meetings in English, including automatically detected English. The English review path loads Parakeet when it selects passages for review. Add `nemotron` to use the preferred speaker detector. Without that bundle the app can use the core speaker models. The Silero voice activity detector comes with the faster-whisper Python package. The `whisper-base/` folder found in older portable installations is a legacy asset. The current pipeline loads `whisper-turbo/`.

The optional **Resumo local** setting starts off. The `summary` bundle downloads approximately 757 MB and uses about 781 MB on disk, including the CPU runtime. It pins [Liquid LFM2.5 1.2B Instruct Q4_K_M](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF/tree/8ed288026e23958ad9dfa92d53ed773a8eee7125) and [llama.cpp b12992 for Windows x64 CPU](https://github.com/ggml-org/llama.cpp/releases/tag/b12992). The downloader saves the Liquid, llama.cpp and OpenMP license notices alongside the files. Select **Ativar resumo local com o Liquid** during setup or in **Configurações**.

In **Resumo → Gerar resumo**, the CPU model selects short transcript passages. OutVoice copies their text, speaker label and timestamp from the meeting library. The model process ends when the job finishes or is cancelled. The `ler_resumo` MCP tool reads saved excerpts.

```powershell
.\.venv\Scripts\python.exe .\scripts\fetch-models.py --bundle core --bundle english
.\.venv\Scripts\python.exe .\scripts\fetch-models.py --bundle nemotron
```

## Verify or repair an installation

The lock file records the download URL, byte count and SHA-256 for each asset. Archives also have a pinned hash for every installed member. Downloads go to a temporary directory on the destination drive. The installer verifies the bytes before replacing a file. An interrupted installation can be retried with the same command. Already verified files are reused. [Model lock file](../scripts/models.lock.json)

Use `--dest` to prepare or inspect a different model folder. To move an offline installation, copy the resulting `modelos` directory next to `app` on the destination computer. Verification needs no network connection and exits with status 1 if any selected file is missing or has changed.

```powershell
.\.venv\Scripts\python.exe .\scripts\fetch-models.py --verify-only --dest 'D:\OutVoice\modelos'
```

## Credits and model licenses

| Component | Publisher, conversion and terms |
| --- | --- |
| Whisper large-v3-turbo | OpenAI publishes the multilingual model under MIT. Dropbox Dash converted the weights to FP16 CTranslate2. OutVoice uses that conversion at revision `0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf`. [OpenAI model card](https://huggingface.co/openai/whisper-large-v3-turbo) · [Dropbox Dash conversion](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/tree/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf) |
| pyannote segmentation 3.0 | The pyannote team publishes this model under MIT (copyright CNRS). Accessing the original checkpoint on Hugging Face requires accepting the publisher's conditions. OutVoice uses the public ONNX conversion distributed and documented by sherpa-onnx, including its MIT notice. The file installed as `segmentacao.onnx` is the archive's full-precision `model.onnx`. [Original checkpoint and access conditions](https://huggingface.co/pyannote/segmentation-3.0) · [sherpa-onnx conversion](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/models.html#sherpa-onnx-pyannote-segmentation-3-0) |
| TitaNet-S | NVIDIA's TitaNet-S model card specifies the NeMo Toolkit license (Apache 2.0). OutVoice uses the sherpa-onnx ONNX export for speaker embeddings. [TitaNet-S model card](https://catalog.ngc.nvidia.com/orgs/nvidia/nemo/models/titanet_small) · [NeMo license](https://github.com/NVIDIA/NeMo/blob/2331b063d6f0282fa79c32e4e780db6cc7ef19f2/LICENSE) · [sherpa-onnx release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) |
| Parakeet TDT 0.6B v2 | NVIDIA publishes the English model under CC BY 4.0. The sherpa-onnx project converted it to ONNX and quantized it to INT8. OutVoice uses the converted encoder, decoder, joiner and token list as published. Preserve the credit to NVIDIA, the conversion credit, and the license when sharing these files. [Model card](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) · [Conversion](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/nemo-transducer-models.html) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Nemotron 3 Diarization | NVIDIA publishes the Q8_0 GGUF under OpenMDW-1.1. OutVoice pins revision `52a432672732425e4c19765b9fec9b5810e6f4ba` and installs the model card and license. Preserve the license and applicable notices of origin when distributing the weights. [Model card](https://huggingface.co/nvidia/Nemotron-3-Diarization) · [OpenMDW-1.1 agreement](https://openmdw.ai/license/1-1/) |
| NeMo-Speech.cpp | NVIDIA's v0.3.1 Windows x86_64 CPU release supplies `nemo-speech.exe` and its DLLs. The runner is Apache-2.0. The installer also copies the release's license, notice and third-party license directory. The bundled libraries, including the Microsoft runtime DLLs, have their respective terms. [Release](https://github.com/NVIDIA/NeMo-Speech.cpp/releases/tag/v0.3.1) · [Third-party notices](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/v0.3.1/THIRD_PARTY_NOTICES.md) |

The source repository contains the installer, the lock file and these credits. The individual model licenses and the native runtime notices apply to the files installed under `modelos/`.
