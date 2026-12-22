"""Materiais de estudo: converte os PDFs dos projetos em notas do Obsidian, uma por capítulo.

O usuário solta o PDF em projetos/<Nome>/ no cofre. O Jarvis cria, ao lado dele, a pasta
projetos/<Nome>/materiais/<Livro>/ com:
- um índice (Livro.md) com os capítulos e o número de páginas;
- uma nota por capítulo, com o texto de cada página e um link para a página no PDF original.
Assim o Claude abre só o trecho que interessa e cita a página.
"""

import json
import re
import threading
from datetime import datetime
from pathlib import Path

import pymupdf
import pymupdf4llm

PAGINAS_POR_PARTE = 15  # quando o PDF não tem sumário
_trava = threading.Lock()
_cofre: Path | None = None
_estado: Path | None = None


def configurar(cofre: Path, estado: Path) -> None:
    global _cofre, _estado
    _cofre, _estado = cofre, estado


def _nome(texto: str) -> str:
    return " ".join(re.sub(r'[\\/:*?"<>|#^\[\]]', " ", texto).split()).strip(" .")[:80] or "Parte"


def _carregar() -> dict:
    try:
        return json.loads(_estado.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _gravar(dados: dict) -> None:
    _estado.parent.mkdir(exist_ok=True)
    _estado.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")


def pendentes() -> list[Path]:
    """PDFs novos ou alterados dentro das pastas de projeto (fora das pastas materiais/)."""
    pasta = _cofre / "projetos"
    if not pasta.is_dir():
        return []
    feitos = _carregar()
    achados = []
    for pdf in sorted(pasta.glob("*/**/*.pdf")):
        if "materiais" in pdf.relative_to(pasta).parts:
            continue
        info = pdf.stat()
        marca = f"{info.st_size}:{int(info.st_mtime)}"
        if feitos.get(pdf.relative_to(_cofre).as_posix(), {}).get("marca") != marca:
            achados.append(pdf)
    return achados


def _partes(doc: pymupdf.Document) -> list[tuple[str, int, int]]:
    """(título, primeira página, última página), contando do zero. Usa o sumário do PDF se houver."""
    total = doc.page_count
    sumario = [(t, p - 1) for nivel, t, p, *_ in doc.get_toc() if nivel == 1 and 1 <= p <= total]
    inicios = []
    for titulo, pagina in sumario:
        if not inicios or pagina > inicios[-1][1]:
            inicios.append((titulo.strip() or "Parte", pagina))
    if len(inicios) < 2:
        return [(f"Páginas {i + 1} a {min(i + PAGINAS_POR_PARTE, total)}", i, min(i + PAGINAS_POR_PARTE, total) - 1)
                for i in range(0, total, PAGINAS_POR_PARTE)]
    if inicios[0][1] > 0:
        inicios.insert(0, ("Início", 0))
    return [(t, p, (inicios[i + 1][1] - 1) if i + 1 < len(inicios) else total - 1)
            for i, (t, p) in enumerate(inicios)]


def converter(pdf: Path) -> dict:
    """Converte um PDF e devolve um resumo: livro, páginas, partes, páginas sem texto e o índice."""
    relativo = pdf.relative_to(_cofre)
    projeto = relativo.parts[1]
    livro = _nome(pdf.stem)
    destino = _cofre / "projetos" / projeto / "materiais" / livro
    destino.mkdir(parents=True, exist_ok=True)
    link_pdf = relativo.as_posix()
    with pymupdf.open(pdf) as doc:
        paginas = pymupdf4llm.to_markdown(doc, page_chunks=True, show_progress=False, use_ocr=False)
        textos = [p.get("text", "") for p in paginas]
        partes = _partes(doc)
        total = doc.page_count
    vazias = [i + 1 for i, t in enumerate(textos) if len(t.strip()) < 20]
    linhas_indice = []
    for n, (titulo, ini, fim) in enumerate(partes, 1):
        arquivo = f"{n:02d} {_nome(titulo)}"
        corpo = [
            "---", f"livro: \"[[{livro}]]\"", f"projeto: \"[[{projeto}]]\"", f"paginas: {ini + 1}-{fim + 1}",
            "tags: [material]", "---", "", f"# {titulo}", "",
            f"Do livro [[{livro}]], páginas {ini + 1} a {fim + 1}.", "",
        ]
        for i in range(ini, fim + 1):
            texto = textos[i].strip() if i < len(textos) else ""
            # Os títulos da página descem dois níveis, para ficarem abaixo de "## Página N".
            texto = re.sub(r"^(#{1,4}) ", lambda m: "#" * (len(m.group(1)) + 2) + " ", texto, flags=re.M)
            corpo += [f"## Página {i + 1}", "", f"[[{link_pdf}#page={i + 1}|Abrir no PDF]]", "",
                      texto or "_Página sem texto (imagem ou escaneada)._", ""]
        (destino / f"{arquivo}.md").write_text("\n".join(corpo), encoding="utf-8")
        linhas_indice.append(f"- [[{arquivo}|{titulo}]], páginas {ini + 1} a {fim + 1}")
    aviso = ""
    if len(vazias) > total / 2:
        aviso = ("\n> [!warning] A maior parte das páginas não tem texto: o PDF parece escaneado. "
                 "O Jarvis ainda não lê imagens de páginas; peça uma versão com texto ao professor.\n")
    indice = destino / f"{livro}.md"
    indice.write_text(
        f"---\nprojeto: \"[[{projeto}]]\"\ntags: [material, indice]\noriginal: \"[[{link_pdf}]]\"\n"
        f"paginas: {total}\nconvertido: {datetime.now():%Y-%m-%d}\n---\n\n# {livro}\n\n"
        f"Material do projeto [[{projeto}]], convertido do PDF [[{link_pdf}]] ({total} páginas).\n{aviso}\n"
        "## Capítulos\n\n" + "\n".join(linhas_indice) + "\n\n## Conceitos\n\n"
        "Notas de conceitos criadas a partir deste material (o Jarvis acrescenta aqui).\n",
        encoding="utf-8",
    )
    _ligar_ao_projeto(_cofre / "projetos" / f"{projeto}.md", f"[[{livro}]]")
    info = pdf.stat()
    with _trava:
        dados = _carregar()
        dados[relativo.as_posix()] = {"marca": f"{info.st_size}:{int(info.st_mtime)}",
                                      "indice": indice.relative_to(_cofre).as_posix(), "paginas": total}
        _gravar(dados)
    return {"livro": livro, "projeto": projeto, "paginas": total, "partes": len(partes),
            "sem_texto": len(vazias), "indice": indice.relative_to(_cofre).as_posix()}


def _ligar_ao_projeto(nota: Path, link: str) -> None:
    """Acrescenta o link do material na seção Materiais da nota do projeto, se ainda não estiver lá."""
    if not nota.exists():
        return
    texto = nota.read_text(encoding="utf-8")
    if link in texto:
        return
    if "## Materiais" in texto:
        texto = texto.replace("## Materiais\n", f"## Materiais\n\n- {link}\n", 1)
    else:
        texto = texto.rstrip() + f"\n\n## Materiais\n\n- {link}\n"
    nota.write_text(texto, encoding="utf-8")
