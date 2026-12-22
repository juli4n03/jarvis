# Jarvis

Assistente por voz em português sobre o Claude Code. Como tudo funciona por baixo está em [docs/ARQUITETURA.md](docs/ARQUITETURA.md), com o diagrama em [docs/pipeline.canvas](docs/pipeline.canvas); os próximos passos, em [docs/MELHORIAS.md](docs/MELHORIAS.md). Você fala, o Whisper transcreve no seu PC, o Claude responde e a voz do Gemini lê em voz alta. Se ela falhar, o Kokoro, que é local, assume.

## Usar

1. Dê dois cliques no atalho **Jarvis** da área de trabalho, ou em `iniciar.bat`. O navegador abre em `http://localhost:8765`.
2. Clique em **Começar** e permita o microfone.
3. Fale e faça uma pausa de cerca de um segundo. Para interromper, fale por cima ou aperte Esc.

Para desligar, feche a janela preta.

## Perguntar ao Gemini

Diga "pergunte ao Gemini" e a pergunta, ou "pergunte ao Gemini também" para repetir a última. Depois, você pode pedir ao Claude para comparar as respostas.

1. Crie uma chave no [Google AI Studio](https://aistudio.google.com/apikey), sem ativar o faturamento.
2. Cole a chave em `chaves.env`, depois de `GEMINI_API_KEY=`, e salve. Não precisa reiniciar.

Só a pergunta é enviada, sem notas nem histórico. No nível gratuito, o Google pode usar o conteúdo para melhorar os produtos dele, então evite assuntos pessoais ou de trabalho. O Gemini responde sem pesquisar na web. Quando o modelo principal está lotado, um mais simples responde no lugar, e a tela mostra qual foi. Se você ativar o faturamento no Google, o uso passa a ser cobrado.

## Medidores de consumo

Abaixo da esfera ficam dois painéis:

- **Claude:** quanto resta das janelas de limite do seu plano (5 horas e semana) e quando cada uma renova. O plano não tem um número fixo de tokens: o Claude Code informa só a porcentagem usada, que se atualiza a cada resposta. Mostra também os tokens que o Jarvis usou hoje e no mês.
- **Gemini:** tokens e custo de hoje e do mês, calculados com o que o Google informa em cada pedido e com os preços do `config.toml`. O Google não oferece forma de consultar o saldo por programa, então clique em **Informar saldo** e digite o valor que aparece no [AI Studio](https://aistudio.google.com/billing). O Jarvis desconta dali o que ele gasta. Gastos de outros programas na mesma conta, como o Novelinhas, não entram na conta: informe o saldo de novo de vez em quando.

Os custos em reais usam a cotação do dólar do Banco Central, atualizada a cada 6 horas. Os números ficam em `dados/consumo.json`.

## Conversas e projetos

A barra lateral lista as conversas, lidas do histórico que o próprio Claude Code grava. Clique numa para retomá-la; passe o mouse para ver um resumo, gerado em segundo plano por um modelo rápido (`modelo_resumo` em `[claude]`, padrão `haiku`). Conversas podem ser fixadas no topo.

Um projeto reúne conversas sobre o mesmo assunto. Ao criar um, o Jarvis cria a nota `projetos/<nome>.md` no cofre; escreva ali o objetivo e os materiais. Em toda conversa do projeto, o Jarvis lê essa nota antes de responder. Fixação, projetos e resumos ficam em `dados/historico.json`.

## O que ele pode fazer

Ele roda no modo automático do Claude Code: uma verificação de segurança aprova o que é seguro e barra o que é arriscado.

- **Sem perguntar:** ler, criar e editar arquivos, rodar comandos, pesquisar na web e usar os conectores para consultar.
- **Com aprovação na tela:** excluir (arquivos, e-mails, eventos, notas), enviar ou responder e-mails, compartilhar arquivos e publicar (por exemplo, `git push`). A lista fica em `PEDIR_APROVACAO`, no `app/cerebro.py`.
- **Nunca:** mexer na pasta `.obsidian`, onde ficam os plugins.

A confirmação de exclusão cobre os comandos comuns, mas um script pode apagar algo sem passar por ela. Mantenha backup do que for importante.

## Privacidade

A sua voz não sai do computador. O texto transcrito vai para a Anthropic e consome o limite do seu plano, como no Claude Code. **O texto das respostas vai para o Google**, que o transforma em voz; no nível gratuito, ele pode ser usado para melhorar os produtos do Google. Para falar tudo localmente, use `motor = "kokoro"` no `config.toml`. O servidor só aceita conexões deste PC. As conversas ficam na pasta `conversas` do cofre, e as notas que o Claude lê para responder também são enviadas à Anthropic.

## Memória

A memória é o cofre do Obsidian indicado em `cofre`, no `config.toml`. O arquivo `CLAUDE.md` do cofre explica ao Claude como as pastas estão organizadas.

## Ajustar

Edite `config.toml` e abra o Jarvis de novo: voz, velocidade, modelo do Claude, esforço e vocabulário. O comportamento fica em `INSTRUCOES`, no `app/cerebro.py`.

## Pastas

O que você usa:

- `iniciar.bat`: abre o Jarvis. O atalho da área de trabalho aponta para ele
- `config.toml`: ajustes de voz, modelos e cofre
- `chaves.env`: sua chave do Gemini. Não compartilhe

O que faz funcionar:

- `app/`: o programa
  - `servidor.py`: liga o navegador, a voz e os modelos
  - `ambiente.py`, `fala.py`, `tela.py`, `anexos.py`, `rotinas.py`: partes do servidor (configuração e log, fila de fala, modo tela, anexos, tarefas de fundo)
  - `tests/`: testes automáticos
  - `cerebro.py`: conversa com o Claude e permissões
  - `gemini.py`: o "pergunte ao Gemini" e a voz do Gemini
  - `voz.py`: transcrição e voz local
  - `consumo.py`: medidores de consumo do Claude e do Gemini
  - `historico.py`: conversas, projetos e resumos da barra lateral
  - `ao_vivo.py`: modo tela com o Gemini ao vivo
  - `materiais.py`: converte os PDFs dos projetos em notas por capítulo
  - `web/`: a tela
  - `jarvis.ico`: o ícone do atalho
- `modelos/`: Whisper e Kokoro (cerca de 2 GB)
- `dados/`: a conversa em andamento e o consumo registrado
- `referencias/`: imagens que inspiraram o projeto e amostras de voz (fora do git)
- `docs/`: arquitetura, diagrama do fluxo (`pipeline.canvas`, abre no Obsidian) e melhorias

Para reinstalar as bibliotecas, rode `uv sync` dentro de `app`.

## Backup do cofre

Uma vez por dia, com o Jarvis aberto, o cofre inteiro vira um commit no repositório privado indicado em `[backup]` no `config.toml` (hoje, `cofre-backup` no seu GitHub). Arquivos acima de 50 MB e o estado das janelas do Obsidian ficam de fora. Para recuperar uma nota apagada ou estragada, peça ao Jarvis ou use `git log` e `git checkout` dentro do cofre.

## Testes e log

Rode `uv run python -m pytest -q tests` dentro de `app`. Os testes não usam a rede nem tocam no cofre ou em `dados/`. O que aparece na janela preta também fica em `dados/jarvis.log`, até três arquivos de 1 MB.

## Detecção da fala

O servidor usa o Silero VAD para saber quando você começou e terminou de falar. Ele separa voz de ruído, como ventilador e teclado, e encerra a fala depois de 0,6 s de silêncio. Se ele cortar você no meio de uma frase, aumente `silencio_ms` em `[escuta]`. Com `detector = "volume"`, volta o detector antigo, que decide pelo volume na própria tela.

## Anexos

O clipe ao lado da caixa de texto anexa arquivos. Também dá para colar com Ctrl+V um print ou um arquivo copiado, ou arrastar arquivos para a janela. Texto colado continua indo para a caixa. Os anexos são gravados em `entrada/anexos/` no cofre, até 40 MB cada, e o Claude lê antes de responder. Numa conversa de projeto, os PDFs vão para a pasta do projeto e viram material de estudo.

## Materiais de estudo

Cada projeto tem uma pasta no cofre com o mesmo nome (`projetos/<Nome>/`). Solte ali o PDF que o professor mandou. Em até meio minuto, o Jarvis converte o arquivo em `projetos/<Nome>/materiais/<Livro>/`: um índice com os capítulos e uma nota por capítulo, com o texto de cada página e um link que abre aquela página no PDF. O link do livro entra na nota do projeto. Nas conversas do projeto, o Claude abre só o capítulo que precisa e cita a página.

Ao estudar, o Jarvis cria notas de conceitos em `notas/`, como `Teorema de Bayes.md`. Cada uma traz links para a página de origem e para os conceitos relacionados, e o grafo do Obsidian vai mostrando o que você aprendeu. As regras ficam no `CLAUDE.md` do cofre. PDFs escaneados, sem texto, ainda não são lidos; o Jarvis avisa quando encontra um.

## Modo tela

O botão **Compartilhar tela** liga uma conversa ao vivo com o Gemini (`gemini-live-1`, seção `[tela]` do `config.toml`). O navegador manda um quadro da tela por segundo e o microfone o tempo todo; o Gemini responde falando e o texto aparece na conversa e no registro do dia. Enquanto está ativo, o Claude não ouve a voz (o campo de texto continua indo para ele). Custa por volta de dois centavos de dólar por minuto, mais a fala. Para encerrar, clique de novo no botão ou em "Parar de compartilhar" na barra do navegador.
