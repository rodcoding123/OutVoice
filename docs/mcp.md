# Connect your AI client

OutVoice runs an MCP server over standard input and output. The client launches a Python process on the same machine and can query the meeting library when the desktop window is closed.

## Codex

Install the Codex CLI and complete the [Windows setup](build.md). From the OutVoice checkout, run:

```powershell
.\scripts\setup.ps1 -RegisterCodex
```

Reopen Codex and ask it to list meetings using **outvoice**. If you move the checkout, register the server again so the paths point to its new location.

## Other desktop clients

Open **Conexão MCP** in the OutVoice sidebar. Copy the generated configuration and merge the `outvoice` entry into your client's list of stdio servers. It includes the absolute interpreter and server paths for this installation.

## Tools

| Tool | What it does |
| --- | --- |
| `listar_reunioes` | List processed meetings with IDs, dates, durations and conversation groups. Pass `grupo` to filter by group name or an empty string to list ungrouped meetings. |
| `buscar_falas` | Search by words or speaker, across the library or within a meeting. |
| `ler_transcricao` | Page through timestamped turns, speaker labels, confidence flags and available recognition alternatives. |
| `ler_ata` | Retrieve notes, quotes, source times, deadlines and items awaiting review. |
| `ler_resumo` | Read the extractive summary already generated on the desktop, with literal quotes, speakers and timestamps. |
| `consultar_preparo` | Read the pending meeting brief and its vocabulary. |
| `preparar_proxima_reuniao` | Set a title, language, optional remote participant and terms for the next recording. |
| `adicionar_vocabulario` | Add terms and pronunciation aliases. Shared entries can be scoped to a client and project. |

For example, ask *“Find the part where we discussed WebRTC, quote both speakers and give me the timestamps.”* To prepare a call, try *“My next meeting is in English. Add WebRTC and NumPy to its glossary.”*

The desktop app processes the audio locally. Your AI client's permissions and data settings govern the text it retrieves. Meeting preparation changes the local brief. Recording starts from the desktop interface.
