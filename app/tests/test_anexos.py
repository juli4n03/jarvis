import base64
import types

import pytest

import anexos
import historico


@pytest.fixture
def jarvis(cofre, monkeypatch):
    monkeypatch.setattr(anexos, "COFRE", cofre)
    return types.SimpleNamespace(cerebro=types.SimpleNamespace(sessao=None), projeto_nova=None)


def b64(dados: bytes) -> str:
    return base64.b64encode(dados).decode()


def test_anexos_vao_para_a_entrada(jarvis):
    [img, txt] = anexos.AnexosMixin.guardar_anexos(jarvis, [
        {"nome": "print.png", "dados": b64(b"\x89PNG")},
        {"nome": "../../fora.txt", "dados": b64(b"oi")},
    ])
    assert img.startswith("entrada/anexos/") and img.endswith("print.png")
    assert txt.startswith("entrada/anexos/") and "fora.txt" in txt  # não sai da pasta


def test_pdf_de_projeto_vai_para_a_pasta_do_projeto(jarvis):
    jarvis.projeto_nova = historico.criar_projeto("Bayes")
    a, b = anexos.AnexosMixin.guardar_anexos(jarvis, [{"nome": "aula.pdf", "dados": b64(b"%PDF")}] * 2)
    assert (a, b) == ("projetos/Bayes/aula.pdf", "projetos/Bayes/aula (2).pdf")


def test_anexo_invalido(jarvis):
    with pytest.raises(ValueError):
        anexos.AnexosMixin.guardar_anexos(jarvis, [{"nome": "x", "dados": "@@@"}])
    with pytest.raises(ValueError):
        anexos.AnexosMixin.guardar_anexos(jarvis, [{"nome": "x", "dados": ""}] * 11)


def test_nota_dos_anexos():
    assert anexos.contar_anexos([]) == ""
    assert "- entrada/anexos/a.png" in anexos.contar_anexos(["entrada/anexos/a.png"])
