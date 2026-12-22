# Melhorias propostas

Levantadas em 21/12/2026, lendo o código inteiro. A ordem é pelo valor para o uso principal (estudar com os materiais das matérias) e pelo risco.

## Prioridade alta

1. ~~**Ler PDFs e livros de estudo.**~~ Feito em 21/12/2026 (`materiais.py`). Falta ler PDF escaneado com OCR. É o uso principal, e hoje depende do Claude abrir o PDF por conta própria a cada conversa. Proposta: soltar o PDF na pasta do projeto e o Jarvis converter para Markdown, com capítulos e páginas, em `projetos/<Nome>/materiais/`. A nota do projeto ganha um índice. Assim, cada conversa cita a página e não relê o livro inteiro, o que poupa limite do plano.
2. **Testes automatizados.** Não existe nenhum. Começar pelo que é lógica pura e quebra calado:
   - `gemini.extrair_pergunta`;
   - `DivisorDeFrases`;
   - `historico.ler`, `_limpar_pergunta`, criar e mover projeto;
   - `consumo._preco`.
   Usar `pytest`, com pastas temporárias.
3. **A conversa do modo tela não chega ao Claude.** Ela fica só no registro do dia. Ao encerrar o modo tela, mandar ao Claude um resumo na próxima fala, como já é feito com o "pergunte ao Gemini".
4. **Eco no modo tela.** Sem fone, o microfone pode captar a voz do próprio Gemini, porque a eliminação de eco do navegador não é perfeita. Mostrar um aviso para usar fone e, se necessário, não mandar o microfone enquanto o Gemini fala, deixando a interrupção só pelo botão ou por voz alta.

## Prioridade média

5. **Dividir o `servidor.py`.** São cerca de 550 linhas misturando fala, comandos, histórico e modo tela. Separar em `fala.py` (fila e motores de voz), `comandos.py` e `tela.py`, deixando o servidor só com rotas e WebSocket.
6. **API pública no `gemini.py`.** O `ao_vivo.py` usa `_ler_chave` e `_explicar`, que são privadas. Renomear para `ler_chave` e `explicar_erro`.
7. **Custo exato do modo tela.** Hoje usa um preço médio (1,50 dólar por milhão de tokens). O Google informa os tokens por modalidade em `prompt_tokens_details`: cobrar vídeo, áudio e texto cada um no seu preço.
8. **Mandar a tela só quando ela muda.** Um quadro por segundo com a tela parada é gasto à toa. Comparar uma miniatura com a anterior e pular os quadros iguais pode cortar a maior parte do custo de vídeo numa leitura de PDF.
9. **Detector de voz melhor.** O detector por volume se confunde com ruído e com outras pessoas falando. Trocar pelo Silero VAD, que roda no navegador com ONNX Web ou no servidor, ou usar o VAD do próprio Whisper em blocos.
10. **Menos latência na escuta.** A transcrição só começa depois da pausa. Transcrever enquanto a pessoa fala ou encurtar a pausa quando a frase termina com entonação de pergunta reduz a espera.
11. **Resumos mais baratos.** Hoje usam o Haiku, que consome o limite do plano. Gerar o resumo só quando o mouse passa pela primeira vez, ou usar o Gemini Flash Lite, que custa frações de centavo.
12. **Logs em arquivo.** Trocar os `print` por `logging`, com arquivo rotativo em `dados/jarvis.log`. Hoje, quando a janela preta fecha, o motivo da falha some junto.

## Prioridade baixa

13. **Configuração de exemplo.** Versionar um `config.exemplo.toml` sem caminhos pessoais. O `config.toml` real ficaria fora do git, e o servidor copia o exemplo se ele faltar.
14. **Backup do cofre.** As permissões barram os comandos comuns de exclusão, mas um script pode apagar arquivos sem passar por elas. Fazer um commit automático diário do cofre num repositório privado dá como desfazer qualquer coisa.
15. **Indicador de modelo por mensagem.** Mostrar em cada bolha se quem respondeu foi o Claude, o Gemini ou o modo tela, e qual voz falou.
16. **Testar a interface.** Um teste com Playwright que abre a página, simula as mensagens do servidor e confere a barra lateral, os cartões de aprovação e o modo tela.
17. **Instalação reproduzível.** Hoje é só Windows com GPU NVIDIA. Documentar a instalação do zero: `uv sync`, baixar os modelos e criar o atalho, com um script `instalar.ps1`.
