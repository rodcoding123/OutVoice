<p align="center"><img src="docs/assets/outvoice-cover.png" width="100%" alt="OutVoice · Transcrição local de reuniões para Windows" /></p>

# OutVoice

Grave seu microfone e o áudio da chamada em faixas separadas, leia a conversa por pessoa e consulte as notas pelo seu cliente de IA via MCP. Clique no horário de uma fala para voltar à gravação original.

**[English](README.md)** · [Compilar no Windows](docs/build.md) · [Configurar o MCP](docs/mcp.md) · [Modelos e licenças](docs/models.md)

![Transcrição de uma revisão de produto no OutVoice, com a biblioteca de reuniões na barra lateral.](docs/assets/workspace-pt-BR.png)

| Vozes e filtro por grupo | Notas e falas de origem |
| --- | --- |
| ![Três vozes com amostras e a biblioteca filtrada pelo grupo Produto.](docs/assets/vozes-pt-BR.png) | ![Decisões, responsáveis e prazos no tema claro.](docs/assets/notas-pt-BR.png) |

*As capturas usam reuniões fictícias.*

## Começar no Windows

**[Baixar o ZIP portátil para Windows x64](https://github.com/rodcoding123/OutVoice/releases/latest).** Extraia todo o ZIP e abra **OutVoice.exe**. O Python já vem no pacote. Na primeira abertura, escolha **Instalar todos os modelos** para baixar os modelos de voz. Você pode ativar o resumo opcional com o Liquid na instalação ou mais tarde em **Configurações**.

Use Windows 10 ou 11 de 64 bits, Python 3.11 x64 com Tk e o WebView2 Runtime para a interface moderna. No PowerShell, execute os comandos abaixo. O primeiro preparo baixa as dependências e os modelos. A gravação e a transcrição rodam no seu computador.

```powershell
git clone https://github.com/rodcoding123/OutVoice.git
cd OutVoice
.\scripts\setup.ps1
.\.venv\Scripts\python.exe .\scripts\fetch-models.py
.\OutVoice.exe
```

1. Abra **Nova gravação** e escolha seu microfone e a saída em que ouve a chamada. Outros sons dessa saída também serão gravados. Avise os participantes antes de começar. Para uma gravação existente, escolha **Importar arquivo**.
2. Na aba **Vozes**, ouça amostras para confirmar quem falou. Em **Transcrição**, clique em **A revisar** para conferir as palavras incertas e corrigir o texto a partir do áudio.
3. Em **Notas**, clique em **Ver fala de origem** para conferir a decisão, o compromisso ou o prazo no contexto da conversa.

Clique em **Adicionar a grupo** abaixo do título de uma reunião para criar ou escolher um grupo, como Leads, Devs ou Marketing. Use **Todos os grupos** na biblioteca para filtrar as reuniões. O Codex também pode consultar os grupos via MCP.

**Teste sem fazer uma chamada.** Execute `.\examples\make-demo.ps1` para gerar uma conversa curta com as vozes instaladas no Windows. Importe `examples/outvoice-demo.wav`, selecione inglês e procure em **Notas** o compromisso de sexta-feira.

## Consultar pelo Codex

Com a CLI do Codex instalada, execute `.\scripts\setup.ps1 -RegisterCodex` e reabra o cliente. Experimente perguntar *“Que prazo combinamos? Mostre quem falou, a frase exata e o horário.”* Em outro cliente MCP por stdio, use **Conexão MCP** na barra lateral para copiar a configuração. Os trechos consultados entram no contexto do cliente de IA. [Ferramentas disponíveis](docs/mcp.md)

## Preparar a próxima chamada

Peça ao cliente de IA para preparar uma reunião com título, idioma e vocabulário técnico. Você pode incluir uma pronúncia e a grafia oficial, como **Num Pie → NumPy**. Para reutilizar as correções, indique cliente, projeto e idioma. Se interromper a gravação e começar de novo, **Reutilizar último briefing** recupera o preparo anterior.

## Dados e licença

A pasta local `dados/` reúne os WAVs, as transcrições e o banco SQLite. Para fazer backup, feche o OutVoice e os clientes conectados e copie a pasta inteira. Os testes usam conversas sintéticas e trechos públicos de audiolivros para conferir quem falou nas trocas rápidas. [Como reproduzir os testes](CONTRIBUTING.md#reproduce-the-36-turn-speaker-regression)

O código original do OutVoice usa **GPL-3.0-only**. Cada modelo e componente de terceiros segue os termos de sua própria distribuição. [Licença](LICENSE) · [Fontes dos modelos](docs/models.md)
