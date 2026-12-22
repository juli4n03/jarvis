from datetime import date

from google.genai import types

import ao_vivo
import consumo


def test_preco_em_vigor(monkeypatch):
    monkeypatch.setattr(consumo, "_config", {"precos": [
        {"modelo": "m", "desde": date(2026, 1, 1), "entrada": 0.5, "saida": 9},
        {"modelo": "m", "desde": date(2027, 1, 1), "entrada": 1, "saida": 18},
    ]})
    assert consumo._preco("m", date(2026, 12, 31))["saida"] == 9
    assert consumo._preco("m", date(2027, 1, 1))["saida"] == 18
    assert consumo._preco("m", date(2025, 6, 1)) is None
    assert consumo._preco("outro", date(2026, 6, 1)) is None


def test_custo_do_modo_tela_por_tipo():
    uso = types.UsageMetadata(
        prompt_token_count=176, response_token_count=64, thoughts_token_count=32,
        prompt_tokens_details=[types.ModalityTokenCount(modality="TEXT", token_count=92),
                               types.ModalityTokenCount(modality="IMAGE", token_count=84)],
        response_tokens_details=[types.ModalityTokenCount(modality="AUDIO", token_count=64)],
    )
    esperado = (92 * 0.75 + 84 * 1.00 + 64 * 12.00 + 32 * 4.50) / 1e6
    assert abs(ao_vivo.custo(uso, ao_vivo.PRECOS) - esperado) < 1e-12


def test_custo_sem_detalhes_usa_padrao():
    uso = types.UsageMetadata(prompt_token_count=1000, response_token_count=1000)
    assert abs(ao_vivo.custo(uso, ao_vivo.PRECOS) - (1000 * 0.75 + 1000 * 12) / 1e6) < 1e-12
