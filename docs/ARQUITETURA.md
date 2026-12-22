# Arquitetura do Jarvis

Retrato do projeto em 21/12/2026. O diagrama visual está em [`pipeline.canvas`](pipeline.canvas), que abre no Obsidian. As melhorias propostas estão em [`MELHORIAS.md`](MELHORIAS.md).

## Onde estamos

O Jarvis é um assistente por voz em português. Ele roda no próprio PC: um servidor Python local liga o navegador a três motores.

- **Claude Code**, pelo `claude-agent-sdk`: é o cérebro. Usa o cofre do Obsidian como memória e pasta de trabalho, tem acesso a ferramentas (arquivos, terminal, web, Gmail, Agenda, Drive, Notion) e roda no modo automático de permissões.
- **Gemini**, pelo `google-genai`, com três usos:
  - voz das respostas (TTS em streaming);
  - segunda opinião ("pergunte ao Gemini");
  - modo tela: conversa ao vivo vendo a tela compartilhada.
- **Modelos locais**: o Whisper large v3 turbo transcreve na GPU, e o Kokoro é a voz reserva.

| Recurso | Situação |
|---|---|
| Conversa por voz com o Claude, com interrupção | Funcionando |
| Voz do Gemini, com o Kokoro de reserva automática | Funcionando. Usa o modelo lite-tts por causa do limite diário do nível 1 |
| "Pergunte ao Gemini", com modelo reserva | Funcionando |
| Permissões: automático, com cartão de aprovação para excluir, enviar e publicar | Funcionando |
| Medidores do limite do Claude e do custo do Gemini em reais | Funcionando |
| Histórico de conversas, retomada, fixar, resumo ao passar o mouse | Testado nas partes de trás; a tela ainda não foi vista rodando |
| Projetos com nota de contexto no cofre | Testado nas partes de trás |
| Modo tela com o Gemini ao vivo | Testado de ponta a ponta sem o navegador (imagem e voz sintética) |
| Registro diário das conversas no cofre | Funcionando |
| PDFs dos projetos convertidos em notas por capítulo e página | Testado com um PDF gerado; nenhum material real ainda |

## Componentes

| Arquivo | Papel |
|---|---|
| `iniciar.bat` | Abre o servidor com o Python do `.venv` |
| `config.toml` | Modelos, vozes, cofre, preços, vocabulário do Whisper |
| `chaves.env` | Chave do Gemini (fora do git) |
| `app/servidor.py` | FastAPI, WebSocket, pedidos e comandos da tela. A classe `Jarvis` junta os mixins abaixo |
| `app/ambiente.py` | Configuração, caminhos, registro do dia no cofre e log (`dados/jarvis.log`) |
| `app/fala.py` | Fila de fala: junta frases, escolhe Gemini ou Kokoro, manda o áudio |
| `app/tela.py` | Modo tela: liga o `AoVivo` à conversa e passa a transcrição ao Claude depois |
| `app/anexos.py` | Grava os anexos no cofre e monta a nota para o Claude |
| `app/backup.py` | Commit diário do cofre, enviado a um repositório privado |
| `app/rotinas.py` | Tarefas de fundo: conversão de PDFs, resumos, medidores, lista de conversas |
| `app/tests/` | Testes automáticos (`uv run python -m pytest -q tests`), sem rede e sem tocar no cofre |
| `app/cerebro.py` | Sessão contínua com o Claude Code: opções, permissões, leitura do streaming, retomada e resumos |
| `app/gemini.py` | Segunda opinião com troca de modelo e voz em streaming |
| `app/ao_vivo.py` | Sessão ao vivo do Gemini (Live API), com reconexão por handle |
| `app/voz.py` | Whisper (escuta), Kokoro (fala local) e divisor de frases |
| `app/historico.py` | Lê as sessões do Claude Code, monta a lista, guarda fixadas, projetos e resumos |
| `app/materiais.py` | Converte os PDFs de `projetos/<Nome>/` em índice e capítulos, com PyMuPDF4LLM |
| `app/consumo.py` | Tokens e custos do Claude e do Gemini, cotação do dólar e saldo |
| `app/web/` | Interface: `index.html`, `app.js` (microfone, VAD, áudio, barra lateral) e `estilo.css` |
| `dados/` | Estado local (fora do git): `sessao.json`, `consumo.json`, `historico.json` |

## Fluxos

### 1. Pergunta por voz ao Claude

1. O navegador capta o microfone a 16 kHz, em blocos de 30 ms, por um AudioWorklet.
2. Com o microfone ligado, cada bloco vai direto ao servidor (byte inicial 2). O `DetectorDeVoz` (Silero VAD, que vem com o faster-whisper) decide o início e o fim da fala:
   - começa depois de cerca de 100 ms de voz, ou 190 ms com limiar mais alto se o Jarvis estiver falando, para o eco não interromper;
   - termina depois de 600 ms de silêncio (`silencio_ms`).
   O servidor avisa a tela com `ouvindo` (ela pausa o áudio) e `transcrevendo`. Com a tecla Espaço, ou com `detector = "volume"`, a tela grava sozinha e manda a fala inteira (byte inicial 1).
3. Se o Silero não carregar, a tela volta ao detector por volume antigo, com cerca de 0,9 s de silêncio.
4. O servidor transcreve com o Whisper na GPU, com filtro de voz e vocabulário próprio. Se for só ruído, responde "vazio" e a tela retoma o áudio pausado.
5. O texto passa por `perguntar()`: cala a resposta anterior, registra a fala no cofre e verifica se é "pergunte ao Gemini".
6. No caso normal, o texto ganha prefixos de contexto e vai ao `Cerebro`: consultas ao Gemini, conversa do modo tela, nota do projeto e anexos.
7. O Claude responde em streaming. Cada pedaço de texto passa pelo `DivisorDeFrases` e entra na fila de fala com o número da geração.
8. `executar_fala` junta as frases que já chegaram (até 400 caracteres) e pede a voz ao Gemini. Se a voz falhar, entram o Kokoro e um descanso de 2 a 15 minutos para a nuvem.
9. O áudio vai à tela com o cabeçalho `<geracao, taxa>`. A tela descarta o áudio de gerações antigas, e é isso que faz a interrupção ser imediata.

### 2. Pergunte ao Gemini

A frase é reconhecida por expressão regular em `gemini.extrair_pergunta`. Só a pergunta é enviada, sem notas nem histórico. A resposta é falada pelo mesmo caminho e fica guardada. Na próxima fala ao Claude, ela vai como nota de contexto, para permitir comparar as respostas.

### 3. Permissões

O modo é `auto`, com `PEDIR_APROVACAO`, que sempre pergunta para excluir, enviar, compartilhar e publicar. O callback `can_use_tool` emite um cartão na tela e fala "Preciso da sua aprovação na tela." A pasta `.obsidian` é bloqueada. Se a tela fecha, os pedidos pendentes são negados.

### 4. Histórico e projetos

O Claude Code grava cada sessão em `~/.claude/projects/<cofre>/<uuid>.jsonl`. O `historico.py` lê esses arquivos, ignorando subagentes, metadados e ferramentas, e monta título e mensagens.

- Resumos: gerados com o Haiku, numa chamada isolada que não grava sessão, só quando o mouse passa por uma conversa sem resumo atual (`resumos = "sempre"` resume todas, uma por minuto). Ficam em cache pelo tamanho do arquivo.
- Abrir uma conversa: chama `cerebro.trocar(id)`, que reinicia o cliente com `resume`.
- Projetos: cada um tem a nota `projetos/<Nome>.md` no cofre. A primeira fala de cada conversa do projeto manda o Claude ler essa nota.

### 5. Modo tela

1. A tela pede `getDisplayMedia`, desenha um quadro por segundo num canvas (até 1280 px) e manda em JPEG, em base64.
2. Enquanto o modo está ativo, todo bloco do microfone vai direto ao Gemini. O servidor repassa sem criar tarefa, para manter a ordem. Enquanto o Gemini fala, a tela troca por silêncio o que não for voz firme, contra o eco.
3. Quadros iguais ao anterior (comparados por uma miniatura de 48 por 27 em tons de cinza) não são mandados; a tela é reenviada no máximo a cada 20 s, mesmo parada.
4. `AoVivo` mantém uma sessão `gemini-live-1` com voz Charon, transcrição de entrada e saída, janela deslizante e retomada por handle quando chega um `go_away`.
5. O áudio de resposta (24 kHz) usa o mesmo canal de áudio. Quando o usuário interrompe, chega `interrupted` e a tela é calada.
6. O custo de cada turno é calculado por tipo de token (texto, áudio, imagem e raciocínio), com os preços de `[tela].precos`.
7. A transcrição da conversa, até 6 mil caracteres, vai ao Claude como nota na fala seguinte.

### 6. Materiais de estudo

1. A cada 20 s, `converter_materiais` procura PDFs novos ou alterados em `projetos/*/`, comparando tamanho e data com `dados/materiais.json`.
2. O PyMuPDF4LLM extrai o Markdown de cada página, sem OCR. O sumário do PDF, no nível 1, define os capítulos. Sem sumário, as partes são de 15 páginas.
3. O resultado vai para `materiais/<Livro>/`:
   - um índice com frontmatter;
   - uma nota por capítulo, com `## Página N` e o link `[[arquivo.pdf#page=N]]`;
   - o link do livro na nota do projeto.
4. Na conversa do projeto, a nota do programa manda o Claude começar pelo índice. O `CLAUDE.md` do cofre manda criar notas de conceito ligadas às páginas: é esse o "cérebro".

### 7. Consumo

- Claude: os eventos de limite viram porcentagens das janelas de 5 horas e da semana. Os tokens são contados por diferença entre respostas.
- Gemini: o uso informado pelo Google vezes os preços do `config.toml`, convertido pela PTAX. O saldo é informado à mão e descontado.
- Tudo é enviado à tela a cada atualização.

## Protocolo do WebSocket

**Da tela para o servidor:**
- Binário: 1º byte 1 = fala completa (Espaço ou detector por volume); 2 = bloco de 30 ms em fluxo (Silero ou modo tela).
- JSON `tipo`: `texto`, `parar`, `nova`, `abrir`, `fixar`, `novo_projeto`, `mover`, `permissao`, `saldo`, `tela_inicio`, `tela_fim`, `quadro`, `resumir`, `escuta_parada`.

**Do servidor para a tela:**
- Binário: `<u32 geração><u32 taxa><PCM Int16>`.
- JSON `tipo`: `pronto`, `voce`, `texto`, `fim_bloco`, `fim`, `fim_fala`, `calar`, `vazio`, `ferramenta`, `gemini`, `permissao`, `permissao_fim`, `erro`, `nota`, `consumo`, `historico`, `conversa`, `tela_fim`, `escuta`, `ouvindo`, `transcrevendo`.

## Segurança e privacidade

- O servidor escuta só em 127.0.0.1. Ele confere `Host` e `Origin`, para barrar ataques de DNS rebinding, e manda uma CSP restritiva.
- A voz bruta não sai do PC no modo normal. O texto vai à Anthropic (Claude) e ao Google (voz).
- No modo tela, a imagem da tela e o áudio do microfone vão ao Google.
- A chave, o estado e os modelos ficam fora do git.
