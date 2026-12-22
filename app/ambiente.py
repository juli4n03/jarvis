"""Configuração, caminhos, registro do dia e log, compartilhados pelos módulos do servidor."""

import logging
import tomllib
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

RAIZ = Path(__file__).parent.parent
CONFIG = tomllib.loads((RAIZ / "config.toml").read_text(encoding="utf-8"))
PORTA = CONFIG["porta"]
COFRE = RAIZ / CONFIG["cofre"]  # caminho absoluto, ou relativo a esta pasta
LIMITE_ANEXO = 40 * 2**20  # por arquivo; em base64 cabe nos 64 MB do WebSocket

log = logging.getLogger("jarvis")


def configurar_log() -> None:
    """Mostra na janela preta e guarda em dados/jarvis.log (até 3 arquivos de 1 MB)."""
    if log.handlers:
        return
    (RAIZ / "dados").mkdir(exist_ok=True)
    arquivo = RotatingFileHandler(RAIZ / "dados" / "jarvis.log", maxBytes=2**20, backupCount=2, encoding="utf-8")
    arquivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    tela = logging.StreamHandler()
    tela.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(arquivo)
    log.addHandler(tela)
    log.setLevel(logging.INFO)


def silencio(taxa: int) -> bytes:
    """Pausa curta entre frases."""
    return bytes(2 * int(taxa * 0.12))


def registrar(quem: str, texto: str) -> None:
    """Guarda a conversa do dia em Markdown, legível no Obsidian."""
    if not texto.strip():
        return
    agora = datetime.now()
    arquivo = COFRE / "conversas" / f"{agora:%Y-%m-%d}.md"
    arquivo.parent.mkdir(exist_ok=True)
    novo = not arquivo.exists()
    with arquivo.open("a", encoding="utf-8") as saida:
        if novo:
            saida.write(f"# Conversas de {agora:%d/%m/%Y}\n\n")
        saida.write(f"**{agora:%H:%M} {quem}:** {texto.strip()}\n\n")
