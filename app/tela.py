"""Modo tela: liga a sessão ao vivo do Gemini à conversa e ao áudio da tela."""

import asyncio

import ao_vivo
import gemini
from ambiente import CONFIG, log, registrar


class TelaMixin:
    # ---------- modo tela ----------

    async def abrir_tela(self) -> None:
        if self.tarefa_ao_vivo:
            return
        await self.calar()
        await self.cerebro.interromper()
        self.ao_vivo = ao_vivo.AoVivo(CONFIG.get("tela", {}), self.evento_tela)
        self.tarefa_ao_vivo = asyncio.create_task(self.rodar_tela(self.ao_vivo))

    async def rodar_tela(self, sessao: "ao_vivo.AoVivo") -> None:
        erro = None
        try:
            await sessao.executar()
        except asyncio.CancelledError:
            pass
        except Exception as falha:
            erro = str(falha) if isinstance(falha, gemini.ErroGemini) else "O modo tela parou por um erro."
            log.info(f"Modo tela: {type(falha).__name__}: {falha}")
        finally:
            if self.ao_vivo is sessao:
                self.ao_vivo = self.tarefa_ao_vivo = None
                if self.resposta:
                    registrar("Gemini (tela)", self.resposta)
                    self.resposta = ""
                await self.enviar({"tipo": "tela_fim", "erro": erro})

    async def fechar_tela(self) -> None:
        if self.tarefa_ao_vivo:
            self.tarefa_ao_vivo.cancel()
            await asyncio.gather(self.tarefa_ao_vivo, return_exceptions=True)

    async def evento_tela(self, evento: dict) -> None:
        match evento["tipo"]:
            case "audio":
                await self.enviar_audio(self.geracao, ao_vivo.TAXA_SAIDA, evento["pcm"])
            case "voce":
                registrar("Você (tela)", evento["texto"])
                await self.enviar({"tipo": "voce", "texto": evento["texto"]})
            case "texto":
                self.resposta += evento["texto"]
                await self.enviar({"tipo": "texto", "texto": evento["texto"]})
            case "interrompido":
                self.autor = "Gemini (tela)"
                await self.calar()  # registra o que foi dito e cala o áudio na tela
            case "fim":
                registrar("Gemini (tela)", self.resposta)
                self.resposta = ""
                await self.enviar({"tipo": "fim"})
