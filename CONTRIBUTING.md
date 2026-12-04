# Contributing to OutVoice

OutVoice runs on Windows x64. The transcript library and speaker-timeline tests use temporary data and can run on other platforms. See the [build guide](docs/build.md) for the desktop environment.

## Run the tests

```shell
python -m pip install numpy
python -m unittest discover -s tests -v
node --check app/web/workspace.js
node --check app/web/dialogs.js
```

## Report an audio issue

Describe the Windows version, input and output devices, meeting language and whether you recorded live or imported a file. If a speaker label or word was wrong, give the expected and actual results using a short, invented example. A two-track synthetic recording makes echo and speaker handoffs easier to reproduce. Keep real conversations, personal vocabulary, databases and access tokens out of public issues and pull requests.

## Make a change

Keep each pull request focused on one behavior. For a transcription or speaker change, include a small regression test and describe what it measures. For a desktop change, include a screenshot from a synthetic meeting. The desktop bridge and MCP server both use `app/store.py`, so check both callers when changing stored fields or transcript queries.
