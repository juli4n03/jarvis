"""Consumo do Claude (limites do plano) e do Gemini (tokens, custo e saldo estimado).

O plano do Claude não tem um número fixo de tokens: o Claude Code informa a porcentagem usada de
cada janela de limite. O Google não oferece API de saldo: você informa o saldo na tela e o Jarvis
desconta o custo estimado de cada pedido que ele mesmo faz.
"""

import logging
import json
import math
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

log = logging.getLogger("jarvis")

RAIZ = Path(__file__).parent.parent
ARQUIVO = RAIZ / "dados" / "consumo.json"
TOKENS_AUDIO_POR_SEGUNDO = 25  # segundo a documentação do Google
JANELAS = {"five_hour": "5 horas", "seven_day": "Semana"}

_trava = threading.Lock()
_dados: dict | None = None
_config: dict = {}
versao = 0  # muda a cada registro; o servidor reenvia o resumo à tela quando ela muda


def configurar(config: dict) -> None:
    global _config
    _config = config


# ---------- arquivo ----------

def _carregar() -> dict:
    global _dados
    if _dados is None:
        try:
            lido = json.loads(ARQUIVO.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lido = {}
        _dados = {"gemini": {"dias": {}, "saldo": None}, "claude": {"dias": {}, "limites": {}}, "dolar": None}
        for chave in ("gemini", "claude"):
            if isinstance(lido.get(chave), dict):
                _dados[chave].update(lido[chave])
        if isinstance(lido.get("dolar"), dict):
            _dados["dolar"] = lido["dolar"]
    return _dados


def _gravar() -> None:
    global versao
    versao += 1
    ARQUIVO.parent.mkdir(exist_ok=True)
    provisorio = ARQUIVO.with_suffix(".tmp")
    provisorio.write_text(json.dumps(_dados, ensure_ascii=False, indent=1), encoding="utf-8")
    provisorio.replace(ARQUIVO)


def _somar(destino: dict, **valores) -> None:
    for nome, valor in valores.items():
        destino[nome] = destino.get(nome, 0) + valor


# ---------- Gemini ----------

def _preco(modelo: str, dia: date) -> dict | None:
    """Preço em vigor no dia: o de início mais recente que já começou."""
    validos = [p for p in _config.get("precos", []) if p["modelo"] == modelo and p["desde"] <= dia]
    return max(validos, key=lambda p: p["desde"], default=None)


def registrar_gemini(tipo: str, modelo: str, entrada: int, saida: int, estimado: bool = False,
                     usd: float | None = None) -> None:
    """Soma um pedido ao dia. `tipo` é "voz", "texto" ou "tela"; `saida` inclui o raciocínio.

    `usd` substitui o cálculo pela tabela de preços, quando quem chama já sabe o custo exato.
    """
    hoje = date.today()
    preco = _preco(modelo, hoje) if usd is None else {"exato": True}
    if usd is None:
        usd = (entrada * preco["entrada"] + saida * preco["saida"]) / 1e6 if preco else 0.0
    with _trava:
        dia = _carregar()["gemini"]["dias"].setdefault(hoje.isoformat(), {})
        _somar(dia.setdefault(tipo, {}), entrada=entrada, saida=saida, usd=usd, pedidos=1,
               sem_preco=0 if preco else 1, estimados=int(estimado))
        _gravar()


def informar_saldo(valor: float, moeda: str) -> None:
    if moeda not in ("BRL", "USD") or not math.isfinite(valor) or not 0 <= valor <= 1_000_000:
        raise ValueError("saldo inválido")
    with _trava:
        dados = _carregar()
        dados["gemini"]["saldo"] = {
            "valor": valor, "moeda": moeda, "gasto_usd_antes": _gasto_total(dados),
            "em": datetime.now().isoformat(timespec="minutes"),
        }
        _gravar()


def _gasto_total(dados: dict) -> float:
    return sum(uso.get("usd", 0) for dia in dados["gemini"]["dias"].values() for uso in dia.values())


def atualizar_dolar() -> None:
    """Cotação de venda do dólar (PTAX) mais recente do Banco Central. Bloqueia: rode numa thread."""
    hoje = date.today()
    inicio = hoje - timedelta(days=10)
    url = (
        "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
        "CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
        f"?@dataInicial='{inicio:%m-%d-%Y}'&@dataFinalCotacao='{hoje:%m-%d-%Y}'"
        "&$format=json&$select=cotacaoVenda,dataHoraCotacao"
    )
    try:
        with urllib.request.urlopen(url, timeout=15) as resposta:
            cotacoes = json.load(resposta)["value"]
        ultima = max(cotacoes, key=lambda c: c["dataHoraCotacao"])
    except Exception as erro:
        log.info(f"Cotação do dólar indisponível agora: {erro}")
        return
    with _trava:
        _carregar()["dolar"] = {"valor": float(ultima["cotacaoVenda"]), "data": ultima["dataHoraCotacao"][:10]}
        _gravar()


def _reais_por_dolar(dados: dict) -> float | None:
    fixo = _config.get("cotacao_dolar") or 0
    if fixo > 0:
        return float(fixo)
    return (dados.get("dolar") or {}).get("valor")


# ---------- Claude ----------

def registrar_claude(tokens: int, saida: int) -> None:
    if tokens <= 0:
        return
    with _trava:
        dia = _carregar()["claude"]["dias"].setdefault(date.today().isoformat(), {})
        _somar(dia, tokens=tokens, saida=saida, respostas=1)
        _gravar()


def registrar_limites_claude(bruto: dict) -> None:
    """Guarda a porcentagem usada de cada janela, como o Claude Code informa."""
    janelas = dict(bruto.get("unifiedWindows") or {})
    tipo = bruto.get("rateLimitType")
    if not janelas and tipo and bruto.get("utilization") is not None:
        janelas[tipo] = {"utilization": bruto["utilization"], "resetsAt": bruto.get("resetsAt"),
                         "status": bruto.get("status")}
    if not janelas:
        return
    with _trava:
        limites = _carregar()["claude"]["limites"]
        for nome, janela in janelas.items():
            if janela.get("utilization") is not None:
                limites[nome] = {
                    "usado": float(janela["utilization"]), "renova": janela.get("resetsAt"),
                    "bloqueado": janela.get("status") == "rejected", "em": time.time(),
                }
        _gravar()


# ---------- resumo para a tela ----------

def resumo() -> dict:
    with _trava:
        dados = json.loads(json.dumps(_carregar()))  # cópia, para ler fora da trava
    hoje = date.today()
    mes = f"{hoje:%Y-%m}"
    agora = time.time()

    janelas = []
    for nome, rotulo in JANELAS.items():
        limite = dados["claude"]["limites"].get(nome)
        if not limite:
            continue
        renovou = bool(limite["renova"]) and limite["renova"] <= agora
        janelas.append({
            "nome": rotulo,
            "restante": 100.0 if renovou else max(0.0, 100 * (1 - limite["usado"])),
            "renova": None if renovou else limite["renova"],
            "bloqueado": limite["bloqueado"] and not renovou,
            "em": limite["em"],
        })
    dias_claude = dados["claude"]["dias"]

    # Gemini: os custos são guardados em dólar e mostrados na moeda do saldo.
    saldo = dados["gemini"]["saldo"]
    moeda = saldo["moeda"] if saldo else _config.get("moeda", "BRL")
    cambio = 1.0 if moeda == "USD" else _reais_por_dolar(dados)
    if cambio is None:  # sem cotação, mostra em dólar
        moeda, cambio = "USD", 1.0

    def periodo(prefixo: str) -> dict:
        usos = [u for d, tipos in dados["gemini"]["dias"].items() if d.startswith(prefixo) for u in tipos.values()]
        return {
            "tokens": sum(u.get("entrada", 0) + u.get("saida", 0) for u in usos),
            "custo": sum(u.get("usd", 0) for u in usos) * cambio,
            "pedidos": sum(u.get("pedidos", 0) for u in usos),
        }

    restante = minutos = None
    if saldo and saldo["moeda"] == moeda:
        gasto_desde = (_gasto_total(dados) - saldo["gasto_usd_antes"]) * cambio
        restante = saldo["valor"] - gasto_desde
        preco_voz = _preco(_config.get("modelo_voz", ""), hoje)
        if preco_voz:
            custo_minuto = TOKENS_AUDIO_POR_SEGUNDO * 60 * preco_voz["saida"] / 1e6 * cambio
            minutos = max(restante, 0) / custo_minuto
    return {
        "tipo": "consumo",
        "claude": {
            "janelas": janelas,
            "hoje": dias_claude.get(hoje.isoformat(), {}),
            "mes": sum(d.get("tokens", 0) for k, d in dias_claude.items() if k.startswith(mes)),
        },
        "gemini": {
            "moeda": moeda,
            "hoje": periodo(hoje.isoformat()),
            "mes": periodo(mes),
            "saldo": restante,
            "saldo_informado": saldo is not None,
            "saldo_em": saldo and saldo["em"],
            "minutos_voz": minutos,
            "cotacao": None if moeda == "USD" else cambio,
        },
    }
