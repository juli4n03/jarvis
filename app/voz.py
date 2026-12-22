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


class DetectorDeVoz:
    """Decide início e fim da fala com o Silero VAD, a partir do microfone em fluxo contínuo (16 kHz).

    O Silero distingue voz de ruído (ventilador, teclado, cliques) muito melhor que o volume, e por isso
    a pausa que encerra a fala pode ser mais curta. O modelo vem junto com o faster-whisper.
    """

    JANELA = 512  # amostras por decisão (32 ms), exigido pelo modelo
    CONTEXTO = 64

    def __init__(self, silencio_ms: int = 600, maximo_s: int = 60):
        from faster_whisper.utils import get_assets_path

        opcoes = onnxruntime.SessionOptions()
        opcoes.inter_op_num_threads = opcoes.intra_op_num_threads = 1
        opcoes.log_severity_level = 4
        self.sessao = onnxruntime.InferenceSession(
            str(Path(get_assets_path()) / "silero_vad_v6.onnx"), opcoes, providers=["CPUExecutionProvider"]
        )
        self.fim_janelas = max(4, round(silencio_ms / 32))
        self.maximo = maximo_s * TAXA_ESCUTA
        self.reiniciar()

    def reiniciar(self) -> None:
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.contexto = np.zeros(self.CONTEXTO, dtype=np.float32)
        self.resto = np.zeros(0, dtype=np.float32)
        self.antes: list[np.ndarray] = []  # ~320 ms antes do início, para não cortar a primeira sílaba
        self.fala: list[np.ndarray] = []
        self.falando = False
        self.seguidas = self.quietas = 0

    def probabilidade(self, janela: np.ndarray) -> float:
        entrada = np.concatenate([self.contexto, janela])[None, :]
        saida, self.h, self.c = self.sessao.run(None, {"input": entrada, "h": self.h, "c": self.c})
        self.contexto = janela[-self.CONTEXTO:]
        return float(saida.reshape(-1)[0])

    def receber(self, pcm: bytes, jarvis_falando: bool = False) -> list[tuple[str, np.ndarray | None]]:
        """Devolve eventos: ("inicio", None) e ("fim", áudio da fala inteira)."""
        audio = np.concatenate([self.resto, np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768])
        n = len(audio) // self.JANELA * self.JANELA
        self.resto = audio[n:]
        eventos = []
        # Enquanto o Jarvis fala, exige voz mais clara e mais longa: o eco da caixa de som não interrompe.
        limiar, exigidas = (0.75, 6) if jarvis_falando else (0.5, 3)
        for i in range(0, n, self.JANELA):
            janela = audio[i:i + self.JANELA]
            p = self.probabilidade(janela)
            if not self.falando:
                self.antes = (self.antes + [janela])[-10:]
                self.seguidas = self.seguidas + 1 if p > limiar else 0
                if self.seguidas >= exigidas:
                    self.falando, self.fala, self.antes, self.quietas = True, self.antes, [], 0
                    eventos.append(("inicio", None))
                continue
            self.fala.append(janela)
            self.quietas = self.quietas + 1 if p < 0.35 else 0
            if self.quietas >= self.fim_janelas or len(self.fala) * self.JANELA >= self.maximo:
                eventos.append(("fim", np.concatenate(self.fala)))
                self.falando, self.fala, self.seguidas = False, [], 0
        return eventos
