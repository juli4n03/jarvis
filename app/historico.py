"""Histórico das conversas: lido dos arquivos que o próprio Claude Code grava de cada sessão.

O Jarvis guarda à parte só o que é dele: quais conversas estão fixadas e o resumo de cada uma.
"""

import json
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).parent.parent
ARQUIVO = RAIZ / "dados" / "historico.json"
ID_VALIDO = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
LIMITE_LISTA = 60

_trava = threading.Lock()
_pasta: Path | None = None
_cofre: Path | None = None
_dados: dict | None = None


def configurar(cofre: Path) -> None:
    """O Claude Code guarda as sessões em ~/.claude/projects/<caminho do cofre com hífens>."""
    global _pasta, _cofre
    _cofre = cofre
    nome = re.sub(r"[^A-Za-z0-9]", "-", str(cofre.resolve()))
    _pasta = Path.home() / ".claude" / "projects" / nome


# ---------- arquivo próprio ----------

def _carregar() -> dict:
    global _dados
    if _dados is None:
        try:
            _dados = json.loads(ARQUIVO.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _dados = {}
        _dados.setdefault("sessoes", {})
        _dados.setdefault("cache", {})
        _dados.setdefault("projetos", {})
    return _dados


def _gravar() -> None:
    ARQUIVO.parent.mkdir(exist_ok=True)
    provisorio = ARQUIVO.with_suffix(".tmp")
    provisorio.write_text(json.dumps(_dados, ensure_ascii=False, indent=1), encoding="utf-8")
    provisorio.replace(ARQUIVO)


def _sessao(id_: str) -> dict:
    return _carregar()["sessoes"].setdefault(id_, {})


# ---------- leitura das sessões do Claude Code ----------

def arquivo_da(id_: str) -> Path | None:
    if not _pasta or not ID_VALIDO.match(id_):
        return None
    arquivo = _pasta / f"{id_}.jsonl"
    return arquivo if arquivo.is_file() else None


def _limpar_pergunta(texto: str) -> str | None:
    texto = texto.strip()
    if texto.startswith("[Nota do programa:"):  # contexto do Gemini que o Jarvis acrescenta
        fim = texto.rfind("]\n\n")
        texto = texto[fim + 3:].strip() if fim >= 0 else ""
    if not texto or texto.startswith("<"):  # comandos internos do Claude Code
        return None
    return texto


def ler(arquivo: Path) -> dict:
    """Título e mensagens visíveis (o que você disse e o que o Jarvis respondeu)."""
    titulo, criada, mensagens = None, None, []
    with arquivo.open(encoding="utf-8", errors="replace") as linhas:
        for linha in linhas:
            try:
                item = json.loads(linha)
            except ValueError:
                continue
            if not isinstance(item, dict):  # linha válida em JSON, mas não é um registro
                continue
            tipo = item.get("type")
            if tipo == "ai-title" and item.get("aiTitle"):
                titulo = item["aiTitle"]
                continue
            if tipo not in ("user", "assistant") or item.get("isSidechain") or item.get("isMeta"):
                continue
            if item.get("isCompactSummary"):
                continue
            conteudo = (item.get("message") or {}).get("content")
            if tipo == "user":
                if not isinstance(conteudo, str) or not (texto := _limpar_pergunta(conteudo)):
                    continue
                criada = criada or item.get("timestamp")
                mensagens.append({"quem": "voce", "texto": texto})
            else:
                partes = [b.get("text", "") for b in conteudo or [] if isinstance(b, dict) and b.get("type") == "text"]
                texto = "\n\n".join(p.strip() for p in partes if p.strip())
                if not texto:
                    continue
                if mensagens and mensagens[-1]["quem"] == "jarvis":  # mesma resposta, entre ferramentas
                    mensagens[-1]["texto"] += "\n\n" + texto
                else:
                    mensagens.append({"quem": "jarvis", "texto": texto})
    if not titulo and mensagens:
        primeira = mensagens[0]["texto"]
        titulo = primeira if len(primeira) <= 60 else primeira[:57].rstrip() + "…"
    return {"titulo": titulo or "Conversa sem título", "criada": criada, "mensagens": mensagens}


def _resumo_da_lista(id_: str, arquivo: Path) -> dict | None:
    """Dados de uma sessão para a lista, relendo o arquivo só quando ele muda."""
    estado = arquivo.stat()
    cache = _carregar()["cache"].get(id_)
    if not cache or cache["tam"] != estado.st_size:
        conversa = ler(arquivo)
        if not conversa["mensagens"]:
            cache = {"tam": estado.st_size, "vazia": True}
        else:
            primeira = conversa["mensagens"][0]["texto"]
            cache = {
                "tam": estado.st_size, "titulo": conversa["titulo"], "criada": conversa["criada"],
                "mensagens": len(conversa["mensagens"]), "previa": primeira[:200],
            }
        _carregar()["cache"][id_] = cache
    if cache.get("vazia"):
        return None
    sessao = _sessao(id_)
    resumo = sessao.get("resumo") if sessao.get("resumo_tam") else None
    return {
        "id": id_, "titulo": cache["titulo"], "criada": cache["criada"],
        "atualizada": datetime.fromtimestamp(estado.st_mtime).isoformat(timespec="seconds"),
        "mensagens": cache["mensagens"], "fixada": bool(sessao.get("fixada")),
        "projeto": sessao.get("projeto") if sessao.get("projeto") in _carregar()["projetos"] else None,
        "resumo": resumo, "resumo_atual": sessao.get("resumo_tam") == estado.st_size, "previa": cache["previa"],
    }


def lista() -> list[dict]:
    if not _pasta or not _pasta.is_dir():
        return []
    with _trava:
        arquivos = sorted(_pasta.glob("*.jsonl"), key=lambda a: a.stat().st_mtime, reverse=True)
        fixadas = {i for i, s in _carregar()["sessoes"].items() if s.get("fixada") or s.get("projeto")}
        itens = []
        for arquivo in arquivos:
            id_ = arquivo.stem
            if not ID_VALIDO.match(id_):
                continue
            if len(itens) >= LIMITE_LISTA and id_ not in fixadas:
                continue
            if item := _resumo_da_lista(id_, arquivo):
                itens.append(item)
        _gravar()
    return itens


def fixar(id_: str, fixada: bool) -> None:
    if not arquivo_da(id_):
        raise ValueError("conversa desconhecida")
    with _trava:
        _sessao(id_)["fixada"] = fixada
        _gravar()


# ---------- projetos ----------

def _nome_de_arquivo(nome: str) -> str:
    return " ".join(re.sub(r'[\\/:*?"<>|#^\[\]]', " ", nome).split()).strip(" .") or "Projeto"


def projetos() -> list[dict]:
    with _trava:
        itens = [{"id": i, **p} for i, p in _carregar()["projetos"].items()]
    return sorted(itens, key=lambda p: p["nome"].lower())


def criar_projeto(nome: str) -> str:
    """Cria o projeto e sua nota de contexto em projetos/ no cofre. Não sobrescreve nota existente."""
    nome = " ".join(nome.split())[:60]
    if not nome:
        raise ValueError("nome vazio")
    with _trava:
        dados = _carregar()
        for id_, projeto in dados["projetos"].items():
            if projeto["nome"].lower() == nome.lower():
                return id_
        sem_acento = unicodedata.normalize("NFKD", nome.lower()).encode("ascii", "ignore").decode()
        base = re.sub(r"[^a-z0-9]+", "-", sem_acento).strip("-") or "projeto"
        id_, n = base, 2
        while id_ in dados["projetos"]:
            id_, n = f"{base}-{n}", n + 1
        nota = f"projetos/{_nome_de_arquivo(nome)}.md"
        arquivo = _cofre / nota
        arquivo.parent.mkdir(exist_ok=True)
        arquivo.with_suffix("").mkdir(exist_ok=True)  # pasta onde o usuário solta os PDFs
        if not arquivo.exists():
            arquivo.write_text(
                f"# {nome}\n\n"
                "Contexto deste projeto. O Jarvis lê esta nota em toda conversa do projeto.\n\n"
                "## Objetivo\n\n\n## Materiais\n\nSolte os PDFs na pasta deste projeto: o Jarvis converte cada um em notas "
                "por capítulo e põe o link aqui.\n\n"
                "## Combinados\n\nComo o Jarvis deve trabalhar aqui.\n",
                encoding="utf-8",
            )
        dados["projetos"][id_] = {"nome": nome, "nota": nota, "criado": datetime.now().isoformat(timespec="seconds")}
        _gravar()
    return id_


def mover(id_: str, projeto: str | None) -> None:
    if not arquivo_da(id_):
        raise ValueError("conversa desconhecida")
    with _trava:
        if projeto is not None and projeto not in _carregar()["projetos"]:
            raise ValueError("projeto desconhecido")
        _sessao(id_)["projeto"] = projeto
        _gravar()


def projeto_da(id_: str | None) -> dict | None:
    """Projeto de uma conversa, com o nome e o caminho da nota."""
    if not id_:
        return None
    with _trava:
        dados = _carregar()
        pid = dados["sessoes"].get(id_, {}).get("projeto")
        projeto = dados["projetos"].get(pid)
    return {"id": pid, **projeto} if projeto else None


def dados_do_projeto(pid: str | None) -> dict | None:
    with _trava:
        projeto = _carregar()["projetos"].get(pid or "")
    return {"id": pid, **projeto} if projeto else None


# ---------- resumos ----------

def pendente_de_resumo(atual: str | None, agora: float, folga: float = 120,
                       pedidos: set[str] | None = None) -> tuple[str, Path] | None:
    """A conversa mais recente cujo resumo está velho. A atual espera a conversa parar um pouco.

    Com `pedidos`, só considera essas conversas (as que o usuário apontou com o mouse).
    """
    for item in lista():
        if pedidos is not None and item["id"] not in pedidos:
            continue
        arquivo = arquivo_da(item["id"])
        if not arquivo or item["mensagens"] < 2:
            continue
        estado = arquivo.stat()
        if _sessao(item["id"]).get("resumo_tam") == estado.st_size:
            continue
        if item["id"] == atual and agora - estado.st_mtime < folga:
            continue
        return item["id"], arquivo
    return None


def transcricao(arquivo: Path, limite: int = 12_000) -> str:
    linhas = [
        f"{'Usuário' if m['quem'] == 'voce' else 'Jarvis'}: {m['texto']}" for m in ler(arquivo)["mensagens"]
    ]
    texto = "\n\n".join(linhas)
    return texto if len(texto) <= limite else "[início cortado]\n" + texto[-limite:]


def guardar_resumo(id_: str, resumo: str, tamanho: int) -> None:
    with _trava:
        sessao = _sessao(id_)
        sessao["resumo"] = resumo.strip()
        sessao["resumo_tam"] = tamanho
        _gravar()
