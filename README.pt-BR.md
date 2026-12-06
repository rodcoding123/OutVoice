<p align="center"><img src="docs/assets/outvoice-cover.png" width="100%" alt="OutVoice · Transcrição local de reuniões para Windows" /></p>

<h1 align="center">OutVoice</h1>

<p align="center">
  <b>Suas chamadas ficam no seu computador. Cada nota aponta para quem falou.</b><br>
  Grave seu microfone e o áudio da chamada em faixas separadas, leia a conversa por pessoa<br>
  e consulte as notas pelo seu cliente de IA via MCP. Clique no horário de uma fala para voltar à gravação original.
</p>

<p align="center">
  <a href="https://github.com/rodcoding123/OutVoice/releases/latest"><img src="https://img.shields.io/github/v/release/rodcoding123/OutVoice?label=baixar&color=ff5a1f" alt="Última versão"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0b0b0c" alt="Windows 10 ou 11 x64">
  <img src="https://img.shields.io/badge/roda-100%25%20local-0b0b0c" alt="Roda localmente">
  <img src="https://img.shields.io/badge/MCP-servidor-0b0b0c" alt="Servidor MCP">
  <a href="https://github.com/rodcoding123/OutVoice/actions/workflows/checks.yml"><img src="https://github.com/rodcoding123/OutVoice/actions/workflows/checks.yml/badge.svg" alt="Checks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-GPL--3.0-655b86" alt="Licença GPL-3.0"></a>
</p>

<p align="center">
  <a href="https://github.com/rodcoding123/OutVoice/releases/latest"><b>Baixar para Windows</b></a> ·
  <a href="README.md">English</a> ·
  <a href="docs/build.md">Compilar no Windows</a> ·
  <a href="docs/mcp.md">Configurar o MCP</a> ·
  <a href="docs/models.md">Modelos e licenças</a>
</p>

<br>

![Transcrição de uma revisão de produto no OutVoice, com a biblioteca de reuniões na barra lateral.](docs/assets/workspace-pt-BR.png)

| Vozes e filtro por grupo | Notas e falas de origem |
| --- | --- |
| ![Três vozes com amostras e a biblioteca filtrada pelo grupo Produto.](docs/assets/vozes-pt-BR.png) | ![Decisões, responsáveis e prazos no tema claro.](docs/assets/notas-pt-BR.png) |

<sub><i>As capturas usam reuniões fictícias.</i></sub>

## Por que o OutVoice

Resumo é opinião. Gravação é prova.

| | Um gravador de reuniões típico na nuvem | OutVoice |
| --- | --- | --- |
| **Para onde vai o áudio** | Para os servidores do fornecedor | Fica no seu computador. A gravação e a transcrição rodam localmente. |
| **O que você recebe depois** | Um resumo em que você precisa confiar | Notas ligadas à fala exata, a quem falou e ao horário |
| **Conferir uma frase** | Procurar no texto e torcer | Clicar no horário e ouvir o áudio original |
| **Seu assistente de IA** | Preso no app do fornecedor | Qualquer cliente MCP consulta sua biblioteca local |
| **Preço** | Assinatura mensal | Gratuito e de código aberto (GPL-3.0) |

## Começar no Windows

O protótipo **Me ajuda a responder** está disponível na compilação local. Instale e autentique o CLI do Codex ou do Claude Code e selecione uma sessão local que já tenha o contexto. Informe o ID antes da pergunta e aguarde o aviso de que o provedor está pronto. Para sessões longas no Claude Code, você pode marcar **Pré-aquecer o contexto do Claude Code**. Isso faz uma chamada à IA com a sessão escolhida antes da pergunta. Em uma gravação, ative a transcrição ao vivo antes da pergunta e clique em **Gerar sugestão** depois dela. Também é possível testar em uma reunião processada, escolhendo um horário de replay em segundos. Cada pedido lê via MCP até 55 segundos de texto e os entrega a uma cópia temporária da sessão selecionada. A sugestão aparece no OutVoice.

Em **Configurações → Vínculos de assistência**, salve o provedor e a sessão por cliente ou projeto. O OutVoice usa o vínculo do projeto quando o briefing ativo informa um e o vínculo geral do mesmo cliente quando esse projeto fica sem vínculo próprio. Ao clicar em **Iniciar gravação**, a preparação da sessão e da transcrição ao vivo começa em segundo plano. Para gravar sem briefing, escolha um vínculo salvo na tela de início da gravação. O pré-aquecimento do Claude Code é opcional em cada vínculo.

**[Baixar o ZIP portátil para Windows x64](https://github.com/rodcoding123/OutVoice/releases/latest).** Extraia todo o ZIP e abra **OutVoice.exe**. O Python já vem no pacote. Na primeira abertura, escolha **Instalar todos os modelos** para baixar os modelos de voz. Você pode ativar o resumo opcional com o Liquid na instalação ou mais tarde em **Configurações**.

Use Windows 10 ou 11 de 64 bits, Python 3.11 x64 com Tk e o WebView2 Runtime para a interface moderna. No PowerShell, execute os comandos abaixo. O primeiro preparo baixa as dependências e os modelos. A gravação e a transcrição rodam no seu computador.

```powershell
git clone https://github.com/rodcoding123/OutVoice.git
cd OutVoice
.\scripts\setup.ps1
.\.venv\Scripts\python.exe .\scripts\fetch-models.py
.\OutVoice.exe
```

1. Abra **Nova gravação** e escolha seu microfone e a saída em que ouve a chamada. Outros sons dessa saída também serão gravados. Para uma gravação existente, escolha **Importar arquivo**.
2. Na aba **Vozes**, ouça amostras para confirmar quem falou. Em **Transcrição**, clique em **A revisar** para conferir as palavras incertas e corrigir o texto a partir do áudio.
3. Em **Notas**, clique em **Ver fala de origem** para conferir a decisão, o compromisso ou o prazo no contexto da conversa.

Clique em **Adicionar a grupo** abaixo do título de uma reunião para criar ou escolher um grupo, como Leads, Devs ou Marketing. Use **Todos os grupos** na biblioteca para filtrar as reuniões. O Codex também pode consultar os grupos via MCP.

> [!IMPORTANT]
> Avise os participantes antes de gravar. Consentimento não é recurso, é educação.

**Teste sem fazer uma chamada.** Execute `.\examples\make-demo.ps1` para gerar uma conversa curta com as vozes instaladas no Windows. Importe `examples/outvoice-demo.wav`, selecione inglês e procure em **Notas** o compromisso de sexta-feira.

## Consultar pelo Codex

Com a CLI do Codex instalada, execute `.\scripts\setup.ps1 -RegisterCodex` e reabra o cliente. Experimente perguntar *“Que prazo combinamos? Mostre quem falou, a frase exata e o horário.”* Em outro cliente MCP por stdio, use **Conexão MCP** na barra lateral para copiar a configuração. Os trechos consultados entram no contexto do cliente de IA. [Ferramentas disponíveis](docs/mcp.md)

## Preparar a próxima chamada

Peça ao cliente de IA para preparar uma reunião com título, idioma e vocabulário técnico. Você pode incluir uma pronúncia e a grafia oficial, como **Num Pie → NumPy**. Para reutilizar as correções, indique cliente, projeto e idioma. Se interromper a gravação e começar de novo, **Reutilizar último briefing** recupera o preparo anterior.

## Dados e licença

A pasta local `dados/` reúne os WAVs, as transcrições e o banco SQLite. Para fazer backup, feche o OutVoice e os clientes conectados e copie a pasta inteira. Os testes usam conversas sintéticas e trechos públicos de audiolivros para conferir quem falou nas trocas rápidas. [Como reproduzir os testes](CONTRIBUTING.md#reproduce-the-36-turn-speaker-regression)

O código original do OutVoice usa **GPL-3.0-only**. Cada modelo e componente de terceiros segue os termos de sua própria distribuição. [Licença](LICENSE) · [Fontes dos modelos](docs/models.md)

<br>

<p align="center">
  <sub>Feito na esteira do <a href="https://outfight.studio">Outfight</a> por <a href="https://www.linkedin.com/in/rodrigospecter/">Rodrigo Specter</a>.</sub>
</p>
