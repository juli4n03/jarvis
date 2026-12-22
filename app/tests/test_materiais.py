import pymupdf

import historico
import materiais


def criar_pdf(caminho, paginas=8, sumario=True):
    doc = pymupdf.open()
    for i in range(1, paginas + 1):
        doc.new_page().insert_text((72, 72), f"Pagina {i}: a posteriori e proporcional a verossimilhanca.")
    if sumario:
        doc.set_toc([[1, "Probabilidade", 1], [2, "Regras", 2], [1, "Teorema de Bayes", 5]])
    doc.save(caminho)


def test_converte_por_capitulo(cofre, tmp_path):
    historico.criar_projeto("Inferência Bayesiana")
    materiais.configurar(cofre, tmp_path / "materiais.json")
    criar_pdf(cofre / "projetos" / "Inferência Bayesiana" / "Livro.pdf")
    [pdf] = materiais.pendentes()
    feito = materiais.converter(pdf)
    assert (feito["paginas"], feito["partes"], feito["sem_texto"]) == (8, 2, 0)
    pasta = cofre / "projetos" / "Inferência Bayesiana" / "materiais" / "Livro"
    capitulo = (pasta / "02 Teorema de Bayes.md").read_text(encoding="utf-8")
    assert "## Página 5" in capitulo and "Livro.pdf#page=5" in capitulo
    assert "[[02 Teorema de Bayes|Teorema de Bayes]]" in (pasta / "Livro.md").read_text(encoding="utf-8")
    assert "- [[Livro]]" in (cofre / "projetos" / "Inferência Bayesiana.md").read_text(encoding="utf-8")
    assert materiais.pendentes() == []  # já convertido


def test_sem_sumario_divide_em_partes(cofre, tmp_path):
    historico.criar_projeto("Regressão")
    materiais.configurar(cofre, tmp_path / "materiais.json")
    criar_pdf(cofre / "projetos" / "Regressão" / "Notas.pdf", paginas=20, sumario=False)
    feito = materiais.converter(materiais.pendentes()[0])
    assert feito["partes"] == 2  # 15 + 5 páginas
