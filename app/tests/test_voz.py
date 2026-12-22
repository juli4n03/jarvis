import numpy as np
import pytest

from voz import DetectorDeVoz, DivisorDeFrases, limpar_para_fala


def test_divisor_entrega_frases_completas():
    d = DivisorDeFrases()
    frases = d.receber("Olá, tudo bem com você hoje? Vamos ")
    assert frases == ["Olá, tudo bem com você hoje?"]
    assert d.receber("estudar Bayes.") == []
    assert d.finalizar() == ["Vamos estudar Bayes."]


def test_divisor_nao_corta_bloco_de_codigo():
    d = DivisorDeFrases()
    assert d.receber("Veja: ```python\nx = 1.\ny = 2.\n") == []
    assert d.finalizar() == ["Veja: O código está na tela."]


def test_limpar_para_fala():
    assert limpar_para_fala("**Importante:** veja [o site](https://x.com) 😀") == "Importante: veja o site"
    assert limpar_para_fala("- item um\n- item dois") == "item um item dois"


@pytest.fixture(scope="module")
def detector():
    return DetectorDeVoz(silencio_ms=600)


def blocos(sinal):
    for i in range(0, len(sinal), 480):
        yield (np.clip(sinal[i:i + 480], -1, 1) * 32767).astype("<i2").tobytes()


def test_detector_ignora_ruido(detector):
    detector.reiniciar()
    rng = np.random.default_rng(0)
    ruido = rng.normal(0, 0.02, 16000 * 3)
    ruido[::1600] = 0.7  # cliques de teclado
    eventos = [e for b in blocos(ruido) for e in detector.receber(b)]
    assert eventos == []


def test_detector_junta_blocos_quebrados(detector):
    detector.reiniciar()
    detector.receber(bytes(700))  # meio bloco: guarda o resto para a próxima vez
    assert len(detector.resto) == 350
