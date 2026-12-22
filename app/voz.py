"""Voz local: Whisper transcreve e Kokoro fala, tudo no computador."""

import logging
import os
import re
import site
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger("jarvis")

# As DLLs da CUDA vêm pelo pip e precisam estar visíveis antes de carregar o ctranslate2.
for _base in site.getsitepackages():
    for _dll in Path(_base).glob("nvidia/*/bin"):
        os.add_dll_directory(str(_dll))
        os.environ["PATH"] = f"{_dll}{os.pathsep}{os.environ['PATH']}"

import onnxruntime  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from kokoro_onnx import Kokoro  # noqa: E402

onnxruntime.set_default_logger_severity(3)  # só erros

RAIZ = Path(__file__).parent.parent
TAXA_ESCUTA = 16_000


class Escuta:
    def __init__(self, modelo: str, vocabulario: str):
        caminho = str(RAIZ / modelo)
        self.vocabulario = vocabulario or None
        self.trava = threading.Lock()
        try:
            self.whisper = WhisperModel(caminho, device="cuda", compute_type="int8_float16")
            self.transcrever(np.zeros(TAXA_ESCUTA, dtype=np.float32), usar_vad=False)
            self.dispositivo = "GPU"
        except Exception as erro:  # sem CUDA utilizável: segue na CPU, mais devagar
            log.info(f"Whisper: GPU indisponível ({erro}); usando CPU.")
            self.whisper = WhisperModel(caminho, device="cpu", compute_type="int8")
            self.dispositivo = "CPU"

    def transcrever(self, audio: np.ndarray, usar_vad: bool = True) -> str:
        with self.trava:
            segmentos, _ = self.whisper.transcribe(
                audio,
                language="pt",
                beam_size=5,
                vad_filter=usar_vad,  # descarta ruído, que faria o Whisper inventar texto
                hotwords=self.vocabulario,
                condition_on_previous_text=False,
            )
            return " ".join(
                s.text.strip() for s in segmentos if s.no_speech_prob < 0.8
            ).strip()


class Fala:
    def __init__(self, voz: str, velocidade: float):
        self.voz, self.velocidade = voz, velocidade
        gpu = ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"})
        try:
            self._carregar([gpu, "CPUExecutionProvider"])
        except Exception as erro:
            log.info(f"Kokoro: GPU indisponível ({erro}); usando CPU.")
            self._carregar(["CPUExecutionProvider"])

    def _carregar(self, provedores: list) -> None:
        opcoes = onnxruntime.SessionOptions()
        opcoes.log_severity_level = 3
        sessao = onnxruntime.InferenceSession(
            str(RAIZ / "modelos/kokoro-v1.0.onnx"), opcoes, providers=provedores
        )
        self.dispositivo = "GPU" if "CUDAExecutionProvider" in sessao.get_providers() else "CPU"
        self.kokoro = Kokoro.from_session(sessao, str(RAIZ / "modelos/voices-v1.0.bin"))
        # A primeira síntese é lenta; melhor gastar esse tempo na abertura.
        self.sintetizar("Olá.")
        self.sintetizar("Tudo pronto por aqui, pode falar quando quiser.")

    def sintetizar(self, texto: str) -> tuple[bytes, int]:
        """Devolve PCM de 16 bits mono e a taxa de amostragem."""
        audio, taxa = self.kokoro.create(
            texto, voice=self.voz, speed=self.velocidade, lang="pt-br"
        )
        return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes(), taxa


def limpar_para_fala(texto: str) -> str:
    """Remove marcação que não faz sentido em voz alta."""
    texto = re.sub(r"```.*?(```|$)", " O código está na tela. ", texto, flags=re.S)
    texto = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"https?://\S+", "link na tela", texto)
    texto = re.sub(r"^\s*(#+|[-*•]|>)\s+", "", texto, flags=re.M)
    texto = re.sub(r"[*`#|]|__", "", texto)
    texto = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", texto)
    return re.sub(r"\s+", " ", texto).strip()


class DivisorDeFrases:
    """Recebe a resposta aos pedaços e entrega frases completas, para a fala começar cedo."""

    FIM = re.compile(r"[.!?…:;][\"')\]*]*\s+|\n+")
    MINIMO = 15

    def __init__(self):
        self.pendente = ""
        self.primeira = True

    def receber(self, pedaco: str) -> list[str]:
        self.pendente += pedaco
        frases = []
        while (corte := self._corte()) is not None:
            frases.append(self.pendente[:corte])
            self.pendente = self.pendente[corte:]
            self.primeira = False
        return self._limpar(frases)

    def finalizar(self) -> list[str]:
        resto, self.pendente, self.primeira = self.pendente, "", True
        return self._limpar([resto])

    def _corte(self) -> int | None:
        if self.pendente.count("```") % 2:  # bloco de código ainda aberto
            return None
        for fim in self.FIM.finditer(self.pendente):
            if fim.end() >= self.MINIMO and self.pendente[: fim.end()].count("```") % 2 == 0:
                return fim.end()
        if self.primeira and len(self.pendente) > 70:  # adianta a primeira fala na vírgula
            virgula = self.pendente.find(", ", 25)
            if virgula != -1:
                return virgula + 2
        return None

    @staticmethod
    def _limpar(frases: list[str]) -> list[str]:
        limpas = (limpar_para_fala(f) for f in frases)
        return [f for f in limpas if re.search(r"\w", f)]
