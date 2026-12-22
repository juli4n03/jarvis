"""Rotinas em segundo plano e histórico: materiais, resumos, consumo e lista de conversas."""

import asyncio
import time

import backup
import consumo
import historico
import materiais
from ambiente import CONFIG, COFRE, RAIZ, log


class RotinasMixin:
    # ---------- backup do cofre ----------

    async def fazer_backup(self) -> None:
        """Um commit do cofre por dia, enviado ao repositório privado do [backup] no config.toml."""
        opcoes = CONFIG.get("backup", {})
        if not opcoes.get("ativo"):
            return
        estado = RAIZ / "dados" / "backup.json"
        intervalo = float(opcoes.get("horas", 24)) * 3600
        autor = (opcoes.get("autor_nome", "Jarvis"), opcoes.get("autor_email", "jarvis@localhost"))
        await asyncio.sleep(60)  # deixa o Jarvis abrir antes
        while True:
            if time.time() - backup.ultimo(estado) >= intervalo:
                try:
                    await asyncio.to_thread(backup.preparar, COFRE, opcoes.get("remoto", ""), autor)
                    feito = await asyncio.to_thread(backup.fazer, COFRE)
                    await asyncio.to_thread(backup.marcar, estado, time.time(), feito)
                    log.info(f"Backup do cofre: {feito['mudados']} arquivos mudados, enviado: {feito['enviado']}.")
                    if feito["grandes"]:
                        await self.enviar({"tipo": "nota", "texto": (
                            f"Backup do cofre feito, mas {len(feito['grandes'])} arquivos passam de 50 MB e ficaram de fora.")})
                except Exception as erro:
                    log.warning(f"Backup do cofre falhou: {type(erro).__name__}: {erro}")
                    await self.enviar({"tipo": "erro", "texto": "O backup do cofre falhou. Tento de novo em uma hora."})
            await asyncio.sleep(3600)

    # ---------- materiais ----------

    async def converter_materiais(self) -> None:
        """Procura PDFs novos nas pastas dos projetos e converte um por vez."""
        await asyncio.sleep(10)
        while True:
            for pdf in await asyncio.to_thread(materiais.pendentes):
                await self.enviar({"tipo": "nota", "texto": f"Lendo o PDF {pdf.name}…"})
                try:
                    feito = await asyncio.to_thread(materiais.converter, pdf)
                except Exception as erro:
                    log.info(f"Materiais: não converti {pdf}: {type(erro).__name__}: {erro}")
                    await self.enviar({"tipo": "erro", "texto": f"Não consegui ler o PDF {pdf.name}."})
                    continue
                aviso = f" {feito['sem_texto']} páginas estão sem texto." if feito["sem_texto"] else ""
                await self.enviar({"tipo": "nota", "texto": (
                    f"{feito['livro']} pronto: {feito['paginas']} páginas em {feito['partes']} partes, "
                    f"no projeto {feito['projeto']}.{aviso}")})
            await asyncio.sleep(20)

    # ---------- histórico ----------

    async def enviar_historico(self) -> None:
        if not self.tela:
            return
        try:
            itens = await asyncio.to_thread(historico.lista)
            projetos = await asyncio.to_thread(historico.projetos)
        except Exception as erro:
            log.info(f"Histórico: {type(erro).__name__}: {erro}")
            return
        await self.enviar({"tipo": "historico", "atual": self.cerebro.sessao, "conversas": itens,
                           "projetos": projetos, "projeto_nova": self.projeto_nova})

    async def abrir_conversa(self, id_: str) -> None:
        arquivo = historico.arquivo_da(id_)
        if not arquivo:
            await self.enviar({"tipo": "erro", "texto": "Não encontrei essa conversa."})
            return
        async with self.trava_pergunta:
            self.ultima_pergunta, self.consultas = "", []
            self.projeto_nova = None
            await self.calar()
            await self.cerebro.interromper()
            conversa = await asyncio.to_thread(historico.ler, arquivo)
            await self.cerebro.trocar(id_)
            await self.enviar({"tipo": "conversa", "id": id_, "titulo": conversa["titulo"],
                               "mensagens": conversa["mensagens"]})
        await self.enviar_historico()

    async def resumir_conversas(self) -> None:
        """Um resumo por vez, em segundo plano, para o texto que aparece ao passar o mouse.

        Por padrão, só resume a conversa que o mouse apontou ("ao_passar_o_mouse"), para poupar o limite
        do plano. Com resumos = "sempre" no config.toml, resume todas, uma por minuto.
        """
        sempre = CONFIG["claude"].get("resumos", "ao_passar_o_mouse") == "sempre"
        await asyncio.sleep(20)  # deixa o Jarvis terminar de abrir
        while True:
            try:
                pedidos = None if sempre else set(self.pedidos_resumo)
                pendente = None
                if pedidos is None or pedidos:
                    pendente = await asyncio.to_thread(
                        historico.pendente_de_resumo, self.cerebro.sessao, time.time(), 120, pedidos)
                if pedidos and not pendente:
                    self.pedidos_resumo -= pedidos  # os pedidos restantes já estão em dia
                if pendente:
                    id_, arquivo = pendente
                    self.pedidos_resumo.discard(id_)
                    tamanho = arquivo.stat().st_size
                    texto = await asyncio.to_thread(historico.transcricao, arquivo)
                    resumo = await asyncio.wait_for(self.cerebro.resumir(texto), 120)
                    if resumo:
                        await asyncio.to_thread(historico.guardar_resumo, id_, resumo, tamanho)
                        await self.enviar_historico()
                        continue
            except Exception as erro:
                log.info(f"Resumo do histórico: {type(erro).__name__}: {erro}")
                await asyncio.sleep(600)  # sem insistir quando o Claude está fora ou no limite
            await asyncio.sleep(60 if sempre else 2)

    async def acompanhar_consumo(self) -> None:
        """Atualiza os medidores da tela quando algo muda, e a cada minuto (horários de renovação)."""
        enviada, ultima, cotacao_em = None, 0.0, 0.0
        while True:
            agora = time.monotonic()
            if agora - cotacao_em > 6 * 3600 and CONFIG["consumo"].get("moeda", "BRL") == "BRL":
                cotacao_em = agora
                asyncio.create_task(asyncio.to_thread(consumo.atualizar_dolar))
            if self.tela and (consumo.versao != enviada or agora - ultima > 60):
                enviada, ultima = consumo.versao, agora
                await self.enviar(consumo.resumo())
            await asyncio.sleep(1)
