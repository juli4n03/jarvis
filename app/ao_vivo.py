"""Modo tela: conversa ao vivo com o Gemini, que vê a tela compartilhada e ouve o microfone.

O navegador manda o microfone (PCM de 16 bits, 16 kHz) e um quadro JPEG por segundo.
O Gemini responde falando (PCM de 24 kHz) e o texto das falas aparece na conversa.
"""

import logging
import asyncio
from collections.abc import Awaitable, Callable

from google import genai
from google.genai import types

import consumo
import gemini

log = logging.getLogger("jarvis")

TAXA_SAIDA = 24_000
# Dólares por 1 milhão de tokens do gemini-live-1; o config.toml pode trocar.
PRECOS = {"entrada_texto": 0.75, "entrada_audio": 3.00, "entrada_video": 1.00,
          "saida_texto": 4.50, "saida_audio": 12.00}
_TIPO = {"TEXT": "texto", "AUDIO": "audio", "IMAGE": "video", "VIDEO": "video"}


def custo(uso, precos: dict) -> float:
    """Dólares de um turno, a partir do uso por tipo. O raciocínio é cobrado como texto de saída."""
    def somar(detalhes, lado: str) -> tuple[float, int]:
        total, contados = 0.0, 0
        for d in detalhes or []:
            nome = getattr(d.modality, "value", str(d.modality)).upper()
            n = d.token_count or 0
            total += n * precos[f"{lado}_{_TIPO.get(nome, 'texto')}"]
            contados += n
        return total, contados

    entrada, contados_e = somar(uso.prompt_tokens_details, "entrada")
    saida, contados_s = somar(uso.response_tokens_details, "saida")
    # Tokens sem detalhe por tipo: entrada como texto, saída como áudio (o modo tela só responde falando).
    entrada += max(0, (uso.prompt_token_count or 0) - contados_e) * precos["entrada_texto"]
    saida += max(0, (uso.response_token_count or 0) - contados_s) * precos["saida_audio"]
    saida += (uso.thoughts_token_count or 0) * precos["saida_texto"]
    return (entrada + saida) / 1e6
INSTRUCOES = """Você é o Jarvis, assistente por voz do usuário, agora no modo tela: \
você vê a tela que ele compartilha e ouve o que ele fala.
- Responda em português do Brasil, em tom de conversa, curto: uma a três frases, salvo se pedirem mais.
- Comente o que aparece na tela só quando ajudar ou quando ele perguntar. Não descreva a tela sem motivo.
- Se não der para ler algo na tela, diga e peça para ele aproximar ou aumentar.
- Ele estuda Estatística e trabalha com ciência de dados: pode usar termos técnicos."""


class AoVivo:
    def __init__(self, config: dict, avisar: Callable[[dict], Awaitable[None]]):
        self.modelo = config.get("modelo", "gemini-live-1")
        self.voz = config.get("voz", "Charon")
        self.precos = PRECOS | config.get("precos", {})
        self.avisar = avisar
        self.fila: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue(maxsize=400)
        self.handle: str | None = None  # para retomar a sessão quando o Google pede reconexão

    def audio(self, pcm: bytes) -> None:
        self._por("audio", pcm)

    def quadro(self, jpeg: bytes) -> None:
        self._por("video", jpeg)

    def _por(self, tipo: str, dados: bytes) -> None:
        try:
            self.fila.put_nowait((tipo, dados))
        except asyncio.QueueFull:  # conexão lenta: perder um pedaço é melhor que atrasar tudo
            pass

    def _config(self) -> types.LiveConnectConfig:
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voz)
                ),
                language_code="pt-BR",
            ),
            system_instruction=INSTRUCOES,
            input_audio_transcription={},
            output_audio_transcription={},
            # Sem compressão, sessões com vídeo caem em dois minutos.
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            session_resumption=types.SessionResumptionConfig(handle=self.handle),
        )

    def _registrar(self, uso) -> None:
        """Custo exato do turno: cada tipo de token (texto, áudio, imagem) tem o seu preço."""
        entrada = uso.prompt_token_count or 0
        saida = (uso.response_token_count or 0) + (uso.thoughts_token_count or 0)
        usd = custo(uso, self.precos)
        consumo.registrar_gemini("tela", self.modelo, entrada, saida, usd=usd)

    async def executar(self) -> None:
        """Mantém a sessão até ser cancelado; reconecta quando o Google avisa que vai cair."""
        cliente = genai.Client(api_key=gemini.ler_chave(), http_options={"api_version": "v1beta"})
        try:
            falhas = 0
            while True:
                try:
                    async with cliente.aio.live.connect(model=self.modelo, config=self._config()) as sessao:
                        falhas = 0
                        envio = asyncio.create_task(self._enviar(sessao))
                        try:
                            await self._receber(sessao)
                        finally:
                            envio.cancel()
                except asyncio.CancelledError:
                    raise
                except Exception as erro:
                    falhas += 1
                    log.info(f"Modo tela ({self.modelo}): {type(erro).__name__}: {erro}")
                    if falhas >= 2 or not self.handle:
                        raise gemini.ErroGemini(gemini.explicar_erro(erro, self.modelo)) from erro
                await asyncio.sleep(0.5)
        finally:
            await cliente.aio.aclose()

    async def _enviar(self, sessao) -> None:
        while True:
            tipo, dados = await self.fila.get()
            if tipo == "audio":
                await sessao.send_realtime_input(audio=types.Blob(data=dados, mime_type="audio/pcm;rate=16000"))
            else:
                await sessao.send_realtime_input(video=types.Blob(data=dados, mime_type="image/jpeg"))

    async def _receber(self, sessao) -> None:
        voce, resposta, falando = "", "", False
        while True:
            async for msg in sessao.receive():  # cada volta do receive() cobre um turno
                if msg.session_resumption_update and msg.session_resumption_update.resumable:
                    self.handle = msg.session_resumption_update.new_handle or self.handle
                if msg.go_away:
                    return  # o Google vai fechar: sai e reconecta com o handle
                if uso := msg.usage_metadata:
                    self._registrar(uso)
                conteudo = msg.server_content
                if not conteudo:
                    continue
                if conteudo.input_transcription and conteudo.input_transcription.text:
                    voce += conteudo.input_transcription.text
                if conteudo.interrupted:
                    await self.avisar({"tipo": "interrompido", "texto": resposta})
                    resposta, falando = "", False
                if conteudo.model_turn:
                    for parte in conteudo.model_turn.parts or []:
                        if parte.inline_data and parte.inline_data.data:
                            if not falando and voce.strip():
                                await self.avisar({"tipo": "voce", "texto": voce.strip()})
                                voce = ""
                            falando = True
                            await self.avisar({"tipo": "audio", "pcm": parte.inline_data.data})
                if conteudo.output_transcription and conteudo.output_transcription.text:
                    if voce.strip():
                        await self.avisar({"tipo": "voce", "texto": voce.strip()})
                        voce = ""
                    resposta += conteudo.output_transcription.text
                    await self.avisar({"tipo": "texto", "texto": conteudo.output_transcription.text})
                if conteudo.turn_complete:
                    await self.avisar({"tipo": "fim", "texto": resposta})
                    resposta, falando = "", False
