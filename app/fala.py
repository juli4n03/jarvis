"""Fila de fala: junta as frases, escolhe a voz (Gemini ou Kokoro) e manda o áudio à tela."""

import asyncio
import struct
import time

import gemini
from ambiente import CONFIG, log, silencio


class FalaMixin:
    # ---------- fala ----------

    def falar(self, frases: list[str]) -> None:
        for frase in frases:
            self.fila_fala.put_nowait((self.geracao, frase))

    async def executar_fala(self) -> None:
        guardado = None
        while True:
            geracao, frase = guardado or await self.fila_fala.get()
            guardado = None
            if geracao != self.geracao:
                continue
            if frase is None:
                await self.enviar({"tipo": "fim_fala", "geracao": geracao})
                continue
            if self.voz_na_nuvem():
                # Junta o que já chegou: menos pedidos ao Google e entonação mais natural.
                while not guardado and len(frase) < 400 and not self.fila_fala.empty():
                    proxima = self.fila_fala.get_nowait()
                    if proxima[0] == geracao and proxima[1] is not None:
                        frase += " " + proxima[1]
                    else:
                        guardado = proxima
                if await self.falar_na_nuvem(geracao, frase):
                    continue
            try:
                pcm, taxa = await asyncio.to_thread(self.fala.sintetizar, frase)
            except Exception as erro:
                log.info(f"Kokoro não conseguiu falar {frase!r}: {erro}")
                continue
            await self.enviar_audio(geracao, taxa, pcm + silencio(taxa))

    def voz_na_nuvem(self) -> bool:
        return CONFIG["fala"]["motor"] == "gemini" and time.monotonic() >= self.nuvem_volta_em

    async def falar_na_nuvem(self, geracao: int, texto: str) -> bool:
        """Fala com a voz do Gemini. Devolve False se nada tocou e o Kokoro deve assumir."""
        opcoes = CONFIG["fala"]
        audio = gemini.falar(texto, opcoes["modelo_gemini"], opcoes["voz_gemini"])
        tocou = False
        try:
            while True:
                try:
                    pcm = await asyncio.wait_for(anext(audio), 15 if tocou else 5)
                except StopAsyncIteration:
                    break
                if geracao != self.geracao:  # interrompido
                    return True
                await self.enviar_audio(geracao, gemini.TAXA_VOZ, pcm)
                tocou = True
            if not tocou:
                raise RuntimeError("nenhum áudio recebido")
            await self.enviar_audio(geracao, gemini.TAXA_VOZ, silencio(gemini.TAXA_VOZ))
        except Exception as erro:
            codigo = gemini.codigo_do_erro(erro)
            log.info(f"Voz do Gemini: {type(erro).__name__}: {erro}")
            descanso = gemini.espera_pedida(erro) or (900 if codigo in (402, 429) else 120)
            self.nuvem_volta_em = time.monotonic() + min(descanso, 900)
            motivo = {402: "está sem créditos", 429: "chegou ao limite"}.get(codigo, "está indisponível")
            await self.enviar({"tipo": "nota", "texto": f"A voz do Gemini {motivo}. Usando a voz local por enquanto."})
        finally:
            await audio.aclose()
        return tocou

    async def enviar_audio(self, geracao: int, taxa: int, pcm: bytes) -> None:
        if geracao == self.geracao:
            agora = time.monotonic()
            self.audio_ate = max(agora, self.audio_ate) + len(pcm) / 2 / taxa
            await self.enviar(struct.pack("<II", geracao, taxa) + pcm)
