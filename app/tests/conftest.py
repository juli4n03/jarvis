"""Os testes rodam sem rede, sem GPU obrigatória e sem tocar no cofre nem em dados/ de verdade."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture
def cofre(tmp_path, monkeypatch):
    """Cofre e histórico isolados numa pasta temporária."""
    import historico

    pasta_sessoes = tmp_path / "sessoes"
    pasta_sessoes.mkdir()
    monkeypatch.setattr(historico, "ARQUIVO", tmp_path / "historico.json")
    monkeypatch.setattr(historico, "_dados", None)
    monkeypatch.setattr(historico, "_cofre", tmp_path / "cofre")
    monkeypatch.setattr(historico, "_pasta", pasta_sessoes)
    (tmp_path / "cofre").mkdir()
    return tmp_path / "cofre"
