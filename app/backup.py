"""Backup do cofre: um commit por dia num repositório git privado, enviado ao GitHub.

Dá como desfazer qualquer coisa apagada ou estragada no cofre, inclusive por engano do Jarvis:
cada dia fica guardado e pode ser recuperado com o git.
"""

import json
import subprocess
from datetime import datetime
from pathlib import Path

LIMITE_ARQUIVO = 50 * 2**20  # o GitHub recusa arquivos acima de 100 MB; acima disto, fica fora
IGNORAR = """# Gerado pelo Jarvis para o backup do cofre.
.obsidian/workspace*.json
.obsidian/cache
.trash/
.DS_Store
"""


class ErroBackup(Exception):
    pass


def _git(cofre: Path, *args: str, checar: bool = True) -> subprocess.CompletedProcess:
    resultado = subprocess.run(
        ["git", "-C", str(cofre), *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if checar and resultado.returncode != 0:
        raise ErroBackup(f"git {args[0]}: {(resultado.stderr or resultado.stdout).strip()[:300]}")
    return resultado


def preparar(cofre: Path, remoto: str, autor: tuple[str, str]) -> None:
    """Cria o repositório no cofre na primeira vez. Não mexe em nada se ele já existir."""
    if not (cofre / ".git").exists():
        _git(cofre, "init", "-q", "-b", "main")
    if not (cofre / ".gitignore").exists():
        (cofre / ".gitignore").write_text(IGNORAR, encoding="utf-8")
    _git(cofre, "config", "user.name", autor[0])
    _git(cofre, "config", "user.email", autor[1])
    _git(cofre, "config", "core.quotepath", "false")
    atual = _git(cofre, "remote", "get-url", "origin", checar=False)
    if remoto and atual.returncode != 0:
        _git(cofre, "remote", "add", "origin", remoto)
    elif remoto and atual.stdout.strip() != remoto:
        _git(cofre, "remote", "set-url", "origin", remoto)


def _excluir_grandes(cofre: Path) -> list[str]:
    """Põe em .git/info/exclude os arquivos grandes demais, para não travar o envio."""
    grandes = []
    for arquivo in cofre.rglob("*"):
        if ".git" in arquivo.parts or not arquivo.is_file():
            continue
        if arquivo.stat().st_size > LIMITE_ARQUIVO:
            grandes.append("/" + arquivo.relative_to(cofre).as_posix())
    exclude = cofre / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("# Arquivos grandes demais para o backup (gerado pelo Jarvis)\n" + "\n".join(grandes) + "\n",
                       encoding="utf-8")
    return grandes


def fazer(cofre: Path, enviar: bool = True) -> dict:
    """Commit de tudo o que mudou e envio ao GitHub. Devolve quantos arquivos mudaram e os que ficaram de fora."""
    grandes = _excluir_grandes(cofre)
    _git(cofre, "add", "-A")
    mudados = [l for l in _git(cofre, "diff", "--cached", "--name-only").stdout.splitlines() if l]
    if mudados:
        _git(cofre, "commit", "-q", "-m", f"Backup {datetime.now():%Y-%m-%d %H:%M} ({len(mudados)} arquivos)")
    enviado = False
    if enviar and _git(cofre, "remote", checar=False).stdout.strip():
        _git(cofre, "push", "-q", "-u", "origin", "main")
        enviado = True
    return {"mudados": len(mudados), "grandes": grandes, "enviado": enviado}


def ultimo(estado: Path) -> float:
    try:
        return float(json.loads(estado.read_text(encoding="utf-8"))["em"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def marcar(estado: Path, quando: float, resultado: dict) -> None:
    estado.parent.mkdir(exist_ok=True)
    estado.write_text(json.dumps({"em": quando, **resultado}, ensure_ascii=False), encoding="utf-8")
