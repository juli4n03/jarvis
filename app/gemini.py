"""Gemini: segunda opinião (envia só a pergunta, sem notas nem histórico) e voz do Jarvis."""

import logging
import asyncio
import base64
import re
import time
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date
from pathlib import Path

from google import genai

import consumo

log = logging.getLogger("jarvis")

ARQUIVO_CHAVE = Path(__file__).parent.parent / "chaves.env"
ESPERA_INICIAL = 4  # segundos até a primeira palavra, antes de trocar de modelo
DESCANSO = 300  # segundos sem insistir num modelo que falhou
_falhou_em: dict[str, float] = {}

INSTRUCOES = (
    "Você responde a uma pergunta feita por voz, e sua resposta será lida em voz alta. "
    "Responda em português do Brasil, em até quatro frases de texto corrido, sem markdown, listas ou links. "
    "Você não tem acesso à internet: se a resposta depender de algo recente, avise. Hoje é {hoje}."
)

# O Whisper às vezes escreve "Gêmeni", "Jemini" ou "Gemine".
_NOME = r"[gj][ei]m[ie]n[iey]\b"
_COMECO = r"^\W*(?:(?:jarvis|por favor|agora|entao|e|ok|ei)\b\W*)*"
_PEDIDO = re.compile(
    _COMECO
    + r"(?:pergunt\w+|consult\w+|pec\w+|pedir|pede|verifi\w+ com|vej\w+ com|ve com)\s+"
    + r"(?:(?:isso|isto|tambem|a mesma coisa|a mesma pergunta)\s+)*"
    + r"(?:(?:para|pra|pro|ao|a|o|com)\s+)*"
    + _NOME
    + r"\W*"
)
_OPINIAO = re.compile(_COMECO + r"(?:e\s+)?o que (?:e que )?o\s+" + _NOME + r"\s+(?:acha|pensa|diz|diria)\b\W*")
_REPETIR = re.compile(r"^(?:isso|isto|tambem|(?:a )?mesma (?:coisa|pergunta))?\W*(?:tambem)?\W*$")


class ErroGemini(Exception):
    """Mensagem pronta para ser falada ao usuário."""


def _simplificar(texto: str) -> str:
    """Minúsculas sem acento, mantendo o comprimento para os índices valerem no original."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[:1] or c for c in texto)


def extrair_pergunta(texto: str) -> str | None:
    """Pergunta destinada ao Gemini; "" se for para repetir a anterior; None se não for com ele."""
    texto = unicodedata.normalize("NFC", texto)
    simples = _simplificar(texto)
    if achado := _PEDIDO.match(simples):
        pergunta = texto[achado.end():].strip()
        if _REPETIR.match(_simplificar(pergunta)):
            return ""
        return pergunta[:1].upper() + pergunta[1:]
    if achado := _OPINIAO.match(simples):
        resto = texto[achado.end():].strip()
        if _REPETIR.match(re.sub(r"^(?:disso|disto|sobre isso)\b", "isso", _simplificar(resto))):
            return ""
        return f"O que você acha {resto}"
    return None


def ler_chave() -> str:
    try:
        linhas = ARQUIVO_CHAVE.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        linhas = []
    for linha in linhas:
        nome, _, valor = linha.partition("=")
        if nome.strip() == "GEMINI_API_KEY" and valor.strip():
            return valor.strip().strip("\"'")
    raise ErroGemini("Falta a chave do Gemini. Coloque a chave no arquivo chaves.env, na pasta do Jarvis.")


async def perguntar(
    pergunta: str, config: dict, ao_escolher: Callable[[str], Awaitable[None]]
) -> AsyncIterator[str]:
    """Entrega a resposta aos pedaços. Se o modelo principal estiver lotado, usa o reserva."""
    cliente = genai.Client(
        api_key=ler_chave(),
        # Por voz, trocar de modelo é melhor do que o SDK repetir o pedido em silêncio.
        http_options={"retry_options": {"attempts": 1}},
    )
    modelos = [config["modelo"], config.get("reserva")]
    modelos = [m for m in dict.fromkeys(modelos) if m]
    agora = time.monotonic()
    # Quem falhou há pouco vai para o fim da fila (a ordenação mantém o resto como está).
    modelos.sort(key=lambda m: m in _falhou_em and agora - _falhou_em[m] < DESCANSO)
    try:
        for modelo in modelos:
            await ao_escolher(modelo)
            pedacos = _transmitir(cliente, modelo, pergunta, config["raciocinio"])
            try:
                # O último da fila tem mais tempo, porque depois dele não há a quem recorrer.
                espera = 30 if modelo == modelos[-1] else ESPERA_INICIAL
                primeiro = await asyncio.wait_for(anext(pedacos), espera)
            except StopAsyncIteration:
                raise ErroGemini("O Gemini não devolveu nenhuma resposta.") from None
            except Exception as erro:
                explicacao = explicar_erro(erro, modelo)
                if _vale_trocar(erro):
                    _falhou_em[modelo] = time.monotonic()
                if modelo == modelos[-1] or not _vale_trocar(erro):
                    raise ErroGemini(explicacao) from erro
                continue
            yield primeiro
            try:
                async for pedaco in pedacos:
                    yield pedaco
            except Exception as erro:
                raise ErroGemini(explicar_erro(erro, modelo)) from erro
            return
    finally:
        await cliente.aio.aclose()


def _registrar(tipo: str, modelo: str, evento) -> None:
    """Consumo informado pelo Google ao fim do pedido."""
    uso = evento.interaction.usage
    if uso:
        saida = (uso.total_output_tokens or 0) + (uso.total_thought_tokens or 0)  # raciocínio é cobrado
        consumo.registrar_gemini(tipo, modelo, uso.total_input_tokens or 0, saida)


async def _transmitir(cliente, modelo: str, pergunta: str, raciocinio: str) -> AsyncIterator[str]:
    instrucoes = INSTRUCOES.format(hoje=date.today().strftime("%d/%m/%Y"))
    fluxo = await cliente.aio.interactions.create(
        model=modelo,
        input=pergunta,
        system_instruction=instrucoes,
        generation_config={"thinking_level": raciocinio},
        store=False,  # o padrão do Google é guardar a conversa
        stream=True,
        timeout=60,
    )
    texto, completo = "", False
    try:
        async for evento in fluxo:
            if evento.event_type == "step.delta" and evento.delta.type == "text":
                texto += evento.delta.text
                yield evento.delta.text
            elif evento.event_type == "interaction.completed":
                completo = True
                _registrar("texto", modelo, evento)
            elif evento.event_type == "error":
                raise RuntimeError(evento.error)
    finally:
        if not completo and texto:  # interrompido: estimativa de ~4 caracteres por token
            consumo.registrar_gemini("texto", modelo, len(instrucoes + pergunta) // 4, len(texto) // 4, True)


def codigo_do_erro(erro: Exception) -> int | None:
    return getattr(erro, "status_code", None) or getattr(erro, "code", None)


def espera_pedida(erro: Exception) -> int | None:
    """Segundos até o limite liberar, segundo o Google ("retry in 9s", "retry in 13h52m32s")."""
    achado = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+)(?:\.\d+)?s)?", str(erro))
    if not achado or not any(achado.groups()):
        return None
    horas, minutos, segundos = (int(g or 0) for g in achado.groups())
    return horas * 3600 + minutos * 60 + segundos + 1


def _vale_trocar(erro: Exception) -> bool:
    """Lotação, limite ou modelo inexistente mudam de um modelo para outro; chave inválida, não."""
    codigo = codigo_do_erro(erro)
    return isinstance(erro, TimeoutError) or codigo in (404, 429) or (codigo or 0) >= 500


def explicar_erro(erro: Exception, modelo: str) -> str:
    codigo = codigo_do_erro(erro)
    log.info(f"Gemini ({modelo}): {type(erro).__name__} {codigo}: {erro}")
    if codigo == 402:
        return "Os créditos do Gemini acabaram. Recarregue no Google AI Studio."
    if codigo == 429:
        return "O limite do Gemini acabou por enquanto. Tente mais tarde ou pergunte ao Claude."
    if codigo in (401, 403) or "api key" in str(erro).lower():
        return "O Gemini recusou a chave. Confira o arquivo chaves.env."
    if codigo == 404:
        return "O Gemini não encontrou esse modelo. Confira o nome no arquivo config.toml."
    if isinstance(erro, TimeoutError) or codigo == 503:
        return "O Gemini está sobrecarregado agora. Tente de novo daqui a pouco."
    return "Não consegui falar com o Gemini agora."


# ---------- voz ----------

TAXA_VOZ = 24_000
_cliente_voz: tuple[str, genai.Client] | None = None


async def falar(texto: str, modelo: str, voz: str) -> AsyncIterator[bytes]:
    """Entrega o áudio (PCM de 16 bits, mono, 24 kHz) à medida que o Google o gera."""
    global _cliente_voz
    chave = ler_chave()
    if not _cliente_voz or _cliente_voz[0] != chave:  # reaproveita a conexão entre as frases
        opcoes = {"api_version": "v1beta", "retry_options": {"attempts": 1}}
        _cliente_voz = chave, genai.Client(api_key=chave, http_options=opcoes)
    fluxo = await _cliente_voz[1].aio.interactions.create(
        model=modelo,
        input=texto,
        response_format={"type": "audio"},
        generation_config={"speech_config": [{"voice": voz}]},
        store=False,
        stream=True,
        timeout=60,
    )
    recebido, completo = 0, False
    try:
        async for evento in fluxo:
            if evento.event_type == "step.delta" and evento.delta.type == "audio":
                pcm = base64.b64decode(evento.delta.data)
                recebido += len(pcm)
                yield pcm
            elif evento.event_type == "interaction.completed":
                completo = True
                _registrar("voz", modelo, evento)
            elif evento.event_type == "error":
                raise RuntimeError(evento.error)
    finally:
        if not completo and recebido:  # interrompido: estima pelo áudio que chegou
            segundos = recebido / 2 / TAXA_VOZ
            saida = round(segundos * consumo.TOKENS_AUDIO_POR_SEGUNDO)
            consumo.registrar_gemini("voz", modelo, len(texto) // 4, saida, True)
