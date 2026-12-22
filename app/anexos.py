"""Anexos enviados pela tela: grava no cofre e avisa o Claude."""

import base64
import re
from datetime import datetime
from pathlib import Path

import historico
from ambiente import COFRE, LIMITE_ANEXO


class AnexosMixin:
    # ---------- anexos ----------

    def guardar_anexos(self, anexos: list) -> list[str]:
        """Grava os anexos no cofre e devolve os caminhos relativos a ele.

        PDFs de uma conversa de projeto vão para a pasta do projeto, onde viram material de estudo.
        O resto fica em entrada/anexos/.
        """
        if len(anexos) > 10:
            raise ValueError("Mande no máximo dez anexos por vez.")
        sessao = self.cerebro.sessao
        projeto = historico.projeto_da(sessao) if sessao else historico.dados_do_projeto(self.projeto_nova)
        caminhos = []
        for anexo in anexos:
            try:
                dados = base64.b64decode(str(anexo["dados"]), validate=True)
            except (KeyError, TypeError, ValueError):
                raise ValueError("Não consegui ler um dos anexos.") from None
            if len(dados) > LIMITE_ANEXO:
                raise ValueError(f"O anexo {anexo.get('nome')} passa de {LIMITE_ANEXO // 2**20} MB.")
            nome = Path(str(anexo.get("nome") or "anexo")).name
            base, sufixo = historico._nome_de_arquivo(Path(nome).stem)[:80], Path(nome).suffix.lower()[:10]
            sufixo = re.sub(r"[^.a-z0-9]", "", sufixo)
            if sufixo == ".pdf" and projeto:
                pasta = COFRE / projeto["nota"][:-3]
            else:
                pasta = COFRE / "entrada" / "anexos"
                base = f"{datetime.now():%Y-%m-%d %H%M%S} {base}"
            pasta.mkdir(parents=True, exist_ok=True)
            destino, n = pasta / f"{base}{sufixo}", 2
            while destino.exists():
                destino, n = pasta / f"{base} ({n}){sufixo}", n + 1
            destino.write_bytes(dados)
            caminhos.append(destino.relative_to(COFRE).as_posix())
        return caminhos


def contar_anexos(anexos: list[str] | None) -> str:
    if not anexos:
        return ""
    lista = "\n".join(f"- {a}" for a in anexos)
    return (
        "[Nota do programa: o usuário anexou estes arquivos, já gravados no cofre. Leia-os com a ferramenta "
        f"Read antes de responder. Imagens costumam ser prints de tela.\n{lista}]\n\n"
    )
