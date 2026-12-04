# Contributing to OutVoice

OutVoice runs on Windows x64. The transcript library and speaker-timeline tests use temporary data and can run on other platforms. See the [build guide](docs/build.md) for the desktop environment.

## Run the tests

```shell
python -m pip install numpy
python -m unittest discover -s tests -v
node --check app/web/workspace.js
node --check app/web/dialogs.js
```

The handoff tests exercise disputed word timings from the English demo and verify that overlap, a noisy gap or a conflicting second reading leaves an uncertain speaker unresolved. The desktop tests also check that unassigned words do not inflate the voice count.

To exercise capture-independent speaker attribution end to end on Windows, install the full model bundle and run the following from the project root. This generates the shipped demo with installed Windows speech voices, imports it into a temporary library, and checks the opening words and the speaker sequence of all four turns. With two installed English voices it checks an A–B–A–B exchange.

```powershell
$env:OUTVOICE_TEST_DEMO = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_demo_pipeline.py -v
```

### Reproduce the 36-turn speaker regression

The regression mixes short excerpts from three known readers. It compares each turn with its source reader and checks 265 previously scored word intervals. The timestamp fixture records which speaker assignments were correct, wrong or unresolved in v0.1.1. Speaker labels are anonymous throughout processing. The test matches them to the readers only for scoring.

With the Windows model bundle installed, point the test at a local copy of the [LibriSpeech test-clean archive from OpenSLR](https://www.openslr.org/12/). The test constructs the recording in a temporary directory. It verifies the WAV digest before running the same diarizer used by the meeting worker.

```powershell
$env:OUTVOICE_TEST_LIBRISPEECH = 'D:\corpora\test-clean.tar.gz'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_rapid_turns_audio.py -v
```

## Report an audio issue

Describe the Windows version, input and output devices, meeting language and whether you recorded live or imported a file. If a speaker label or word was wrong, give the expected and actual results using a short, invented example. A two-track synthetic recording makes echo and speaker handoffs easier to reproduce. Keep real conversations, personal vocabulary, databases and access tokens out of public issues and pull requests.

## Make a change

Keep each pull request focused on one behavior. For a transcription or speaker change, include a small regression test and describe what it measures. For a desktop change, include a screenshot from a synthetic meeting. The desktop bridge and MCP server both use `app/store.py`, so check both callers when changing stored fields or transcript queries.
