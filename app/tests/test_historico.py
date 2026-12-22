import json

import pytest

import historico


def escrever_sessao(pasta, id_, linhas):
    arquivo = pasta / f"{id_}.jsonl"
    arquivo.write_text("\n".join(json.dumps(l) for l in linhas), encoding="utf-8")
    return arquivo


ID = "12345678-1234-1234-1234-123456789abc"


def test_ler_conversa(cofre):
    arquivo = escrever_sessao(historico._pasta, ID, [
        {"type": "user", "timestamp": "2026-12-21T10:00:00", "message": {"content":
            '[Nota do programa: contexto do Gemini]\n\nQual a capital da Austrália?'}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Vou verificar."}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "..."}]}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "É Camberra."}]}},
        {"type": "user", "isSidechain": True, "message": {"content": "subagente"}},
        {"type": "user", "message": {"content": "<command-name>/clear</command-name>"}},
        {"type": "ai-title", "aiTitle": "Capital da Austrália"},
        "linha quebrada",
    ])
    conversa = historico.ler(arquivo)
    assert conversa["titulo"] == "Capital da Austrália"
    assert conversa["mensagens"] == [
        {"quem": "voce", "texto": "Qual a capital da Austrália?"},
        {"quem": "jarvis", "texto": "Vou verificar.\n\nÉ Camberra."},
    ]


def test_arquivo_da_recusa_caminho_estranho(cofre):
    escrever_sessao(historico._pasta, ID, [])
    assert historico.arquivo_da(ID)
    assert historico.arquivo_da("../../segredo") is None


def test_projetos(cofre):
    pid = historico.criar_projeto("Séries Temporais / 2027")
    assert pid == "series-temporais-2027"
    assert historico.criar_projeto("séries temporais / 2027") == pid  # sem duplicar
    nota = cofre / "projetos" / "Séries Temporais 2027.md"
    assert nota.exists() and (cofre / "projetos" / "Séries Temporais 2027").is_dir()
    escrever_sessao(historico._pasta, ID, [])
    historico.mover(ID, pid)
    assert historico.projeto_da(ID)["id"] == pid
    historico.mover(ID, None)
    assert historico.projeto_da(ID) is None
    with pytest.raises(ValueError):
        historico.mover(ID, "nao-existe")
    with pytest.raises(ValueError):
        historico.criar_projeto("   ")


def test_resumo_so_dos_pedidos(cofre):
    escrever_sessao(historico._pasta, ID, [
        {"type": "user", "message": {"content": "Oi"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Olá!"}]}},
    ])
    assert historico.pendente_de_resumo(None, 1e12, pedidos=set()) is None
    assert historico.pendente_de_resumo(None, 1e12, pedidos={ID})[0] == ID
    tamanho = historico.arquivo_da(ID).stat().st_size
    historico.guardar_resumo(ID, "Saudação.", tamanho)
    assert historico.pendente_de_resumo(None, 1e12) is None
