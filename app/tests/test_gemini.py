import pytest

from gemini import extrair_pergunta


@pytest.mark.parametrize("fala, esperado", [
    ("Pergunte ao Gemini se vale a pena aprender Rust", "Se vale a pena aprender Rust"),
    ("pergunta pro Gemini qual a capital da Austrália", "Qual a capital da Austrália"),
    ("Jarvis, consulte o Gemini: o que é um p-valor?", "O que é um p-valor?"),
    ("Pergunte ao Gemini também", ""),
    ("pergunte isso ao gemini", ""),
    ("O que o Gemini acha disso?", ""),
    ("Me explique o que é um intervalo de confiança", None),
    ("O Gemini é melhor que o Claude?", None),
])
def test_extrair_pergunta(fala, esperado):
    assert extrair_pergunta(fala) == esperado
