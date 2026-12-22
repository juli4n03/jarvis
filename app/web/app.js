"use strict";
const $ = (id) => document.getElementById(id);
const TAXA = 16000;

// ---------- estado ----------
let ws, conectado = false, pronto = false;
let maosLivres = false;      // microfone sempre ouvindo
let espacoPressionado = false;
let falandoUsuario = false, ocupado = false, transcrevendo = false;
let detectorServidor = false;  // o servidor detecta a fala (Silero); a tela só manda o microfone
let gravandoLocal = false;     // gravação decidida aqui (tecla Espaço ou detector por volume)
let geracao = 0, nivel = 0;
let ferramenta = "";
const resumosPedidos = new Set();  // conversas cujo resumo já foi pedido ao servidor

function atualizar() {
  let texto, modo = "";
  if (!conectado) [texto, modo] = ["Sem conexão com o servidor. Tentando de novo…", "sem"];
  else if (!pronto) texto = "Conectando ao Claude…";
  else if (falandoUsuario) [texto, modo] = ["Ouvindo você…", "ouvindo"];
  else if (transcrevendo) [texto, modo] = ["Transcrevendo…", "pensando"];
  else if ($("permissoes").children.length) [texto, modo] = ["Aguardando sua aprovação", "aguardando"];
  else if (fontes.size) [texto, modo] = ["Falando", "falando"];
  else if (ocupado) [texto, modo] = [ferramenta || "Pensando…", "pensando"];
  else if (telaAtiva) texto = "Compartilhando a tela com o Gemini. Pode falar";
  else if (maosLivres) texto = "Pode falar";
  else texto = microfone ? "Microfone desligado" : "Clique em Começar para liberar o microfone.";
  $("estado").textContent = texto;
  $("estado").dataset.modo = modo;
  document.body.dataset.conexao = !conectado ? "sem" : pronto ? "pronto" : "";
  $("parar").hidden = !(ocupado || fontes.size);
}

// ---------- conversa ----------
let bolha = null;
function mensagem(classe, texto) {
  const el = document.createElement("div");
  el.className = `msg ${classe}`;
  el.textContent = texto;
  $("mensagens").append(el);
  rolar();
  return el;
}
function rolar() { $("mensagens").scrollTop = $("mensagens").scrollHeight; }

const NOMES = {
  WebSearch: "Pesquisando na web…", WebFetch: "Lendo uma página…", Read: "Lendo um arquivo…",
  Write: "Escrevendo um arquivo…", Edit: "Editando um arquivo…", Bash: "Executando um comando…",
  PowerShell: "Executando um comando…", Glob: "Procurando arquivos…", Grep: "Procurando nos arquivos…",
};

function pedirPermissao(m) {
  const cartao = document.createElement("div");
  cartao.className = "permissao";
  cartao.dataset.id = m.id;
  const titulo = document.createElement("p");
  titulo.textContent = m.titulo;
  const detalhe = document.createElement("pre");
  detalhe.textContent = m.detalhe;
  const botoes = document.createElement("div");
  for (const [rotulo, permitir] of [["Permitir", true], ["Negar", false]]) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = rotulo;
    if (permitir) b.className = "principal";
    b.onclick = () => enviar({ tipo: "permissao", id: m.id, permitir });
    botoes.append(b);
  }
  cartao.append(titulo, detalhe, botoes);
  $("permissoes").append(cartao);
}

// ---------- servidor ----------
function enviar(dados) {
  if (ws?.readyState === WebSocket.OPEN) ws.send(dados instanceof ArrayBuffer ? dados : JSON.stringify(dados));
}
// Áudio para o servidor: 1º byte 1 = fala inteira, 2 = bloco do microfone em fluxo.
function enviarAudio(tipo, pcm) {
  const pacote = new Uint8Array(1 + pcm.byteLength);
  pacote[0] = tipo;
  pacote.set(new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength), 1);
  enviar(pacote.buffer);
}

function conectar() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  ws.onopen = () => { conectado = true; atualizar(); };
  ws.onclose = (e) => {
    conectado = pronto = ocupado = transcrevendo = false;
    calar();
    pararTela();
    $("permissoes").replaceChildren();
    atualizar();
    if (e.code === 4000) $("estado").textContent = "O Jarvis foi aberto em outra janela.";
    else setTimeout(conectar, 1500);
  };
  ws.onmessage = ({ data }) => {
    if (data instanceof ArrayBuffer) tocar(data);
    else receber(JSON.parse(data));
    atualizar();
  };
}

function receber(m) {
  switch (m.tipo) {
    case "pronto": pronto = true; break;
    case "escuta": detectorServidor = m.detector === "silero"; break;
    case "ouvindo": if (!gravandoLocal) { falandoUsuario = true; pausar(); } break;
    case "transcrevendo": if (!gravandoLocal) { falandoUsuario = false; transcrevendo = true; } break;
    case "calar": geracao = m.geracao; bolha = null; ferramenta = ""; ocupado = false; calar(); break;
    case "voce": {
      transcrevendo = false; ocupado = true;
      const el = mensagem("voce", m.texto);
      for (const nome of m.anexos ?? []) {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = nome;
        el.append(chip);
      }
      break;
    }
    case "vazio": transcrevendo = false; retomar(); break;
    case "texto":
      ocupado = true;
      bolha ??= mensagem("jarvis", "");
      bolha.textContent += m.texto;
      rolar();
      break;
    case "gemini":
      ferramenta = "Perguntando ao Gemini…";
      if (!bolha) bolha = mensagem("gemini", "");
      bolha.dataset.modelo = m.modelo;
      break;
    case "ferramenta":
      bolha = null;
      ferramenta = NOMES[m.nome] ?? "Trabalhando nisso…";
      mensagem("nota", ferramenta);
      break;
    case "permissao": pedirPermissao(m); break;
    case "permissao_fim":
      document.querySelector(`.permissao[data-id="${CSS.escape(m.id)}"]`)?.remove();
      break;
    case "fim": case "fim_fala": ocupado = false; bolha = null; ferramenta = ""; break;
    case "consumo": mostrarConsumo(m); break;
    case "tela_fim":
      if (m.erro) mensagem("erro", m.erro);
      pararTela();
      break;
    case "historico": mostrarHistorico(m); break;
    case "conversa": mostrarConversa(m); break;
    case "nota": mensagem("nota", m.texto); break;
    case "erro": mensagem("erro", m.texto); break;
  }
}

// ---------- medidores de consumo ----------
const compacto = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });
const hora = new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit" });
const diaHora = new Intl.DateTimeFormat("pt-BR", { weekday: "short", hour: "2-digit", minute: "2-digit" });

function tokens(n) { return `${compacto.format(n || 0)} tokens`; }
function dinheiro(valor, moeda) {
  const f = new Intl.NumberFormat("pt-BR", { style: "currency", currency: moeda });
  if (valor > 0 && valor < 0.01) return `menos de ${f.format(0.01)}`;
  return f.format(valor);
}
function quando(segundos) {
  const d = new Date(segundos * 1000);
  return d.toDateString() === new Date().toDateString() ? `às ${hora.format(d)}` : diaHora.format(d);
}

function mostrarConsumo({ claude, gemini }) {
  if (claude.janelas.length) {
    $("claude-janelas").replaceChildren(...claude.janelas.map((j) => {
      const restante = Math.round(j.restante);
      const bloco = document.createElement("div");
      bloco.className = "janela";
      const linha = document.createElement("div");
      const nome = document.createElement("span");
      nome.textContent = j.nome;
      const valor = document.createElement("span");
      valor.textContent = j.bloqueado ? "Esgotado" : `${restante}% restante`;
      linha.append(nome, valor);
      const barra = document.createElement("div");
      barra.className = restante < 20 ? "barra baixa" : "barra";
      barra.setAttribute("role", "meter");
      barra.setAttribute("aria-label", `${j.nome}: ${restante}% restante`);
      barra.setAttribute("aria-valuenow", restante);
      barra.setAttribute("aria-valuemin", 0);
      barra.setAttribute("aria-valuemax", 100);
      const cheio = document.createElement("div");
      cheio.style.width = `${restante}%`;
      barra.append(cheio);
      const renova = document.createElement("p");
      renova.className = "suave";
      renova.textContent = j.renova ? `Renova ${quando(j.renova)}` : "Renovado";
      bloco.append(linha, barra, renova);
      return bloco;
    }));
  }
  const h = claude.hoje;
  $("claude-tokens").textContent = h.respostas
    ? `Jarvis hoje: ${tokens(h.tokens)} em ${h.respostas} ${h.respostas === 1 ? "resposta" : "respostas"} · mês: ${tokens(claude.mes)}`
    : `Jarvis hoje: nenhuma resposta ainda · mês: ${tokens(claude.mes)}`;

  const g = gemini;
  if (g.saldo !== null) {
    $("gemini-saldo").textContent = `${dinheiro(Math.max(g.saldo, 0), g.moeda)} estimado`;
    const partes = [];
    if (g.minutos_voz !== null) partes.push(`cerca de ${compacto.format(Math.floor(g.minutos_voz))} min de voz`);
    partes.push(`informado em ${new Date(g.saldo_em).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" })}`);
    $("gemini-detalhe").textContent = partes.join(" · ");
  } else {
    $("gemini-saldo").textContent = g.saldo_informado ? "Sem cotação do dólar" : "Saldo não informado";
    $("gemini-detalhe").textContent = g.saldo_informado
      ? "Defina cotacao_dolar no config.toml ou informe o saldo em US$."
      : "Copie o saldo do AI Studio para o Jarvis descontar os gastos.";
  }
  $("gemini-uso").textContent =
    `Hoje: ${tokens(g.hoje.tokens)}, ${dinheiro(g.hoje.custo, g.moeda)}. No mês: ${tokens(g.mes.tokens)}, ${dinheiro(g.mes.custo, g.moeda)}.`;
}

$("informar").onclick = () => {
  $("form-saldo").hidden = !$("form-saldo").hidden;
  if (!$("form-saldo").hidden) $("valor-saldo").focus();
};
$("form-saldo").onsubmit = (e) => {
  e.preventDefault();
  let texto = $("valor-saldo").value.replace(/[^\d.,]/g, "");
  if (texto.includes(",")) texto = texto.replace(/\./g, "").replace(",", ".");
  const valor = Number(texto);
  if (!texto || !Number.isFinite(valor)) { $("valor-saldo").setCustomValidity("Digite só o número, como 25,50."); $("valor-saldo").reportValidity(); return; }
  enviar({ tipo: "saldo", valor, moeda: $("moeda-saldo").value });
  $("valor-saldo").value = "";
  $("form-saldo").hidden = true;
};
$("valor-saldo").oninput = () => $("valor-saldo").setCustomValidity("");

// ---------- histórico de conversas ----------
let conversas = [], conversaAtual = null;
const diaMes = new Intl.DateTimeFormat("pt-BR", { day: "numeric", month: "short" });

function quandoFoi(iso) {
  const d = new Date(iso), hoje = new Date();
  const ontem = new Date(hoje); ontem.setDate(hoje.getDate() - 1);
  if (d.toDateString() === hoje.toDateString()) return `hoje, ${hora.format(d)}`;
  if (d.toDateString() === ontem.toDateString()) return `ontem, ${hora.format(d)}`;
  return diaMes.format(d);
}

function itemConversa(c) {
  const li = document.createElement("li");
  li.className = c.id === conversaAtual ? "atual" : "";
  const abrir = document.createElement("button");
  abrir.type = "button";
  abrir.className = "item";
  abrir.setAttribute("aria-describedby", "resumo-flutuante");
  if (c.id === conversaAtual) abrir.setAttribute("aria-current", "true");
  const titulo = document.createElement("span");
  titulo.textContent = c.titulo;
  const data = document.createElement("small");
  data.textContent = quandoFoi(c.atualizada);
  abrir.append(titulo, data);
  abrir.onclick = () => {
    if (c.id !== conversaAtual) enviar({ tipo: "abrir", id: c.id });
    fecharHistorico();
  };
  for (const evento of ["mouseenter", "focus"]) abrir.addEventListener(evento, () => mostrarResumo(c, abrir));
  for (const evento of ["mouseleave", "blur"]) abrir.addEventListener(evento, esconderResumo);
  const acoes = document.createElement("div");
  acoes.className = "acoes";
  if (!c.projeto) {
    const fixar = document.createElement("button");
    fixar.type = "button";
    fixar.textContent = c.fixada ? "Desafixar" : "Fixar";
    fixar.setAttribute("aria-label", `${c.fixada ? "Desafixar" : "Fixar"} a conversa ${c.titulo}`);
    fixar.onclick = () => enviar({ tipo: "fixar", id: c.id, fixada: !c.fixada });
    acoes.append(fixar);
  }
  if (projetos.length) {
    const mover = document.createElement("select");
    mover.setAttribute("aria-label", `Projeto da conversa ${c.titulo}`);
    mover.title = "Mover para um projeto";
    const opcoes = [["", c.projeto ? "Tirar do projeto" : "Mover para…"], ...projetos.map((p) => [p.id, p.nome])];
    for (const [valor, rotulo] of opcoes) {
      const opcao = new Option(rotulo, valor, false, valor === (c.projeto ?? ""));
      if (valor && valor === c.projeto) opcao.disabled = true;
      mover.append(opcao);
    }
    mover.onchange = () => enviar({ tipo: "mover", id: c.id, projeto: mover.value || null });
    acoes.append(mover);
  }
  li.append(abrir, acoes);
  return li;
}

function blocoProjeto(p, itens) {
  const bloco = document.createElement("details");
  bloco.className = "projeto";
  bloco.open = abertos.has(p.id) || itens.some((c) => c.id === conversaAtual) || p.id === projetoNova;
  bloco.ontoggle = () => { bloco.open ? abertos.add(p.id) : abertos.delete(p.id); };
  const titulo = document.createElement("summary");
  const nome = document.createElement("span");
  nome.textContent = p.nome;
  const total = document.createElement("small");
  total.textContent = itens.length;
  titulo.append(nome, total);
  const nova = document.createElement("button");
  nova.type = "button";
  nova.className = "pequeno nova-no-projeto";
  nova.textContent = p.id === projetoNova && !conversaAtual ? "Conversa nova aberta" : "Nova conversa aqui";
  nova.onclick = () => { novaConversa(p.id); fecharHistorico(); };
  const lista = document.createElement("ul");
  lista.append(...itens.map(itemConversa));
  bloco.append(titulo, nova, lista);
  return bloco;
}

let projetos = [], projetoNova = null;
const abertos = new Set();

function mostrarHistorico(m) {
  resumosPedidos.clear();  // a lista mudou: pode valer pedir de novo
  conversas = m.conversas;
  conversaAtual = m.atual;
  projetos = m.projetos ?? [];
  projetoNova = m.projeto_nova ?? null;
  const ids = new Set(projetos.map((p) => p.id));
  const soltas = conversas.filter((c) => !ids.has(c.projeto));
  const fixadas = soltas.filter((c) => c.fixada), recentes = soltas.filter((c) => !c.fixada);
  $("lista-projetos").replaceChildren(...projetos.map((p) => blocoProjeto(p, conversas.filter((c) => c.projeto === p.id))));
  $("projetos-vazio").hidden = projetos.length > 0;
  $("lista-fixadas").replaceChildren(...fixadas.map(itemConversa));
  $("lista-recentes").replaceChildren(...recentes.map(itemConversa));
  $("bloco-fixadas").hidden = !fixadas.length;
  $("historico-vazio").hidden = soltas.length > 0;
  const projeto = projetos.find((p) => p.id === (conversas.find((c) => c.id === conversaAtual)?.projeto ?? projetoNova));
  $("projeto-atual").textContent = projeto ? `Projeto: ${projeto.nome}` : "";
  $("projeto-atual").hidden = !projeto;
}

$("novo-projeto").onclick = () => {
  const aberto = $("form-projeto").hidden;
  $("form-projeto").hidden = !aberto;
  $("novo-projeto").setAttribute("aria-expanded", aberto);
  if (aberto) $("nome-projeto").focus();
};
$("form-projeto").onsubmit = (e) => {
  e.preventDefault();
  const nome = $("nome-projeto").value.trim();
  if (!nome) return;
  enviar({ tipo: "novo_projeto", nome });
  $("nome-projeto").value = "";
  $("form-projeto").hidden = true;
  $("novo-projeto").setAttribute("aria-expanded", "false");
};

function mostrarConversa(m) {
  conversaAtual = m.id;
  pronto = false;
  bolha = null;
  $("permissoes").replaceChildren();
  $("mensagens").replaceChildren();
  for (const msg of m.mensagens) mensagem(msg.quem === "voce" ? "voce" : "jarvis", msg.texto);
  mensagem("nota", `Conversa retomada: ${m.titulo}`);
}

function mostrarResumo(c, alvo) {
  if (c.mensagens >= 2 && !c.resumo_atual && !resumosPedidos.has(c.id)) {
    resumosPedidos.add(c.id);
    enviar({ tipo: "resumir", id: c.id });
  }
  $("resumo-titulo").textContent = c.titulo;
  $("resumo-texto").textContent = c.resumo || (c.mensagens < 2 ? c.previa : `Resumo sendo preparado. Começou com: ${c.previa}`);
  $("resumo-data").textContent = `${c.mensagens} ${c.mensagens === 1 ? "mensagem" : "mensagens"} · ${quandoFoi(c.atualizada)}`;
  const caixa = $("resumo-flutuante");
  caixa.hidden = false;
  const r = alvo.getBoundingClientRect();
  const largura = caixa.offsetWidth, altura = caixa.offsetHeight;
  const esquerda = r.right + 12 + largura < innerWidth ? r.right + 12 : Math.max(8, r.left);
  const topo = r.right + 12 + largura < innerWidth ? r.top : r.bottom + 8;
  caixa.style.left = `${esquerda}px`;
  caixa.style.top = `${Math.max(8, Math.min(topo, innerHeight - altura - 8))}px`;
}
function esconderResumo() { $("resumo-flutuante").hidden = true; }

function fecharHistorico() {
  document.body.classList.remove("historico-aberto");
  $("abrir-historico").setAttribute("aria-expanded", "false");
}
$("abrir-historico").onclick = () => {
  const aberto = document.body.classList.toggle("historico-aberto");
  $("abrir-historico").setAttribute("aria-expanded", aberto);
};

// ---------- fala do Jarvis ----------
const fontes = new Set();
let saida, medidor, proximo = 0;

function tocar(dados) {
  const [ger, taxa] = new Uint32Array(dados, 0, 2);
  if (ger !== geracao || !saida) return;
  const pcm = new Int16Array(dados, 8);
  const audio = saida.createBuffer(1, pcm.length, taxa);
  const canal = audio.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) canal[i] = pcm[i] / 32768;
  const fonte = saida.createBufferSource();
  fonte.buffer = audio;
  fonte.connect(medidor);
  // Ao começar, uma folga pequena evita falhas enquanto o resto do áudio chega.
  if (proximo < saida.currentTime) proximo = saida.currentTime + 0.1;
  fonte.start(proximo);
  proximo += audio.duration;
  fontes.add(fonte);
  fonte.onended = () => { fontes.delete(fonte); atualizar(); };
}
function calar() {
  for (const f of fontes) { f.onended = null; f.stop(); }
  fontes.clear();
  proximo = 0;
  retomar();
}
function pausar() { saida?.suspend(); }
function retomar() { saida?.resume(); }

// ---------- microfone ----------
let microfone = null;
const CAPTURA = `registerProcessor("captura", class extends AudioWorkletProcessor {
  constructor() { super(); this.bloco = new Float32Array(480); this.n = 0; }
  process([entrada]) {
    for (const x of entrada[0] ?? []) {
      this.bloco[this.n++] = x;
      if (this.n === 480) { this.port.postMessage(this.bloco.slice()); this.n = 0; }
    }
    return true;
  }
});`;

async function ligarAudio() {
  saida ??= new AudioContext();
  if (!medidor) {
    medidor = saida.createAnalyser();
    medidor.fftSize = 512;
    medidor.connect(saida.destination);
  }
  await saida.resume();
  if (microfone) return;
  const fluxo = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const entrada = new AudioContext({ sampleRate: TAXA });
  const url = URL.createObjectURL(new Blob([CAPTURA], { type: "text/javascript" }));
  await entrada.audioWorklet.addModule(url);
  URL.revokeObjectURL(url);
  const no = new AudioWorkletNode(entrada, "captura", { numberOfOutputs: 0 });
  no.port.onmessage = ({ data }) => analisar(data);
  entrada.createMediaStreamSource(fluxo).connect(no);
  microfone = { fluxo, entrada, no };
}

// Detecta início e fim da fala pelo volume, adaptando-se ao ruído do ambiente.
// Cada bloco tem 30 ms; o Whisper confirma depois se havia fala de verdade.
const INICIO = 5, FIM = 30, ANTES = 12, MAXIMO = 2000;
let ruido = 0.004, altos = 0, silencio = 0, gravacao = [], anteriores = [];

function analisar(bloco) {
  let soma = 0;
  for (const x of bloco) soma += x * x;
  const rms = Math.sqrt(soma / bloco.length);
  nivel = Math.max(rms * 6, nivel * 0.85);
  if (telaAtiva) {  // modo tela: o Gemini ouve tudo e decide sozinho quando você terminou
    const pcm = new Int16Array(bloco.length);
    // Enquanto ele fala, só passa voz firme (para interromper); o resto vira silêncio, contra o eco.
    const passa = !fontes.size || rms > Math.max(0.03, ruido * 5);
    if (passa) for (let i = 0; i < bloco.length; i++) pcm[i] = Math.max(-1, Math.min(1, bloco[i])) * 32767;
    else if (rms < 0.012) ruido = ruido * 0.97 + rms * 0.03;
    enviarAudio(2, pcm);
    return;
  }
  if (detectorServidor && maosLivres && !gravandoLocal && !espacoPressionado) {
    const pcm = new Int16Array(bloco.length);
    for (let i = 0; i < bloco.length; i++) pcm[i] = Math.max(-1, Math.min(1, bloco[i])) * 32767;
    enviarAudio(2, pcm);
    return;
  }

  if (gravandoLocal) {
    gravacao.push(bloco);
    silencio = rms > Math.max(0.008, ruido * 2.2) ? 0 : silencio + 1;
    if (gravacao.length >= MAXIMO || (!espacoPressionado && silencio >= FIM)) terminarFala();
    return;
  }
  anteriores.push(bloco);
  if (anteriores.length > ANTES + INICIO) anteriores.shift();
  if (espacoPressionado) return comecarFala();
  if (!maosLivres) return;
  // Exige voz mais firme para interromper o Jarvis enquanto ele fala.
  const limiar = Math.max(fontes.size ? 0.025 : 0.012, ruido * 3.5);
  if (rms > limiar) altos++;
  else { altos = Math.max(0, altos - 1); ruido = ruido * 0.97 + rms * 0.03; }
  if (altos >= INICIO) comecarFala();
}
function comecarFala() {
  falandoUsuario = gravandoLocal = true;
  gravacao = anteriores;
  anteriores = [];
  altos = silencio = 0;
  pausar();
  atualizar();
}
function terminarFala() {
  const total = new Int16Array(gravacao.length * 480);
  gravacao.forEach((b, i) => b.forEach((x, j) => {
    total[i * 480 + j] = Math.max(-1, Math.min(1, x)) * 32767;
  }));
  gravacao = [];
  falandoUsuario = gravandoLocal = false;
  transcrevendo = conectado;
  enviarAudio(1, total);
  if (!conectado) retomar();
  atualizar();
}

// ---------- controles ----------
async function alternarMicrofone() {
  try {
    await ligarAudio();
    maosLivres = !maosLivres;
  } catch (erro) {
    mensagem("erro", erro.name === "NotAllowedError"
      ? "O navegador bloqueou o microfone. Libere o acesso no ícone à esquerda do endereço e tente de novo."
      : `Não consegui abrir o microfone: ${erro.message}`);
  }
  if (!maosLivres && gravandoLocal) terminarFala();
  if (!maosLivres && detectorServidor) {
    enviar({ tipo: "escuta_parada" });
    if (falandoUsuario && !gravandoLocal) { falandoUsuario = false; retomar(); }
  }
  $("microfone").textContent = maosLivres ? "Desligar microfone" : microfone ? "Ligar microfone" : "Começar";
  $("microfone").setAttribute("aria-pressed", maosLivres);
  atualizar();
}
function parar() { calar(); enviar({ tipo: "parar" }); atualizar(); }

// ---------- modo tela ----------
let telaAtiva = null;
const LARGURA_QUADRO = 1280;

async function compartilharTela() {
  if (telaAtiva) { enviar({ tipo: "tela_fim" }); return pararTela(); }
  let fluxo;
  try {
    await ligarAudio();
    fluxo = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 5 }, audio: false });
  } catch (erro) {
    if (erro.name !== "NotAllowedError") mensagem("erro", `Não consegui compartilhar a tela: ${erro.message}`);
    return;
  }
  if (falandoUsuario) { gravacao = []; falandoUsuario = gravandoLocal = false; }
  const video = document.createElement("video");
  video.muted = true;
  video.srcObject = fluxo;
  await video.play();
  const quadro = document.createElement("canvas");
  const timer = setInterval(() => mandarQuadro(video, quadro), 1000);
  telaAtiva = { fluxo, timer, miniatura: null, enviadoEm: 0 };
  fluxo.getVideoTracks()[0].onended = () => { enviar({ tipo: "tela_fim" }); pararTela(); };
  enviar({ tipo: "tela_inicio" });
  mensagem("nota", "Modo tela: o Gemini está vendo a sua tela e ouvindo o microfone. Use fone de ouvido, para ele não ouvir a própria voz.");
  $("tela").textContent = "Parar de compartilhar";
  $("tela").setAttribute("aria-pressed", "true");
  atualizar();
}

const MINI_L = 48, MINI_A = 27, REENVIO = 20000;
const mini = Object.assign(document.createElement("canvas"), { width: MINI_L, height: MINI_A });

// Diferença média (0 a 255) entre duas miniaturas em tons de cinza.
function diferenca(a, b) {
  if (!a || !b) return 255;
  let soma = 0;
  for (let i = 0; i < a.length; i++) soma += Math.abs(a[i] - b[i]);
  return soma / a.length;
}

function mandarQuadro(video, quadro) {
  if (!video.videoWidth || !telaAtiva) return;
  // Tela parada não é mandada de novo: corta o custo de vídeo ao ler um PDF, por exemplo.
  const ctx = mini.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(video, 0, 0, MINI_L, MINI_A);
  const rgba = ctx.getImageData(0, 0, MINI_L, MINI_A).data;
  const cinza = new Uint8Array(MINI_L * MINI_A);
  for (let i = 0; i < cinza.length; i++) cinza[i] = (rgba[i * 4] * 3 + rgba[i * 4 + 1] * 6 + rgba[i * 4 + 2]) / 10;
  const agora = performance.now();
  if (diferenca(cinza, telaAtiva.miniatura) < 1.5 && agora - telaAtiva.enviadoEm < REENVIO) return;
  telaAtiva.miniatura = cinza;
  telaAtiva.enviadoEm = agora;
  const escala = Math.min(1, LARGURA_QUADRO / video.videoWidth);
  quadro.width = Math.round(video.videoWidth * escala);
  quadro.height = Math.round(video.videoHeight * escala);
  quadro.getContext("2d").drawImage(video, 0, 0, quadro.width, quadro.height);
  const jpeg = quadro.toDataURL("image/jpeg", 0.7).split(",")[1];
  enviar({ tipo: "quadro", jpeg });
}

function pararTela() {
  if (!telaAtiva) return;
  clearInterval(telaAtiva.timer);
  for (const faixa of telaAtiva.fluxo.getTracks()) faixa.stop();
  telaAtiva = null;
  $("tela").textContent = "Compartilhar tela";
  $("tela").setAttribute("aria-pressed", "false");
  if (conectado) mensagem("nota", "Modo tela encerrado.");
  atualizar();
}

// ---------- anexos ----------
const LIMITE_ANEXO = 40 * 2 ** 20;
let pendentes = [];

function anexar(arquivos) {
  for (const arquivo of arquivos) {
    if (arquivo.size > LIMITE_ANEXO) { mensagem("erro", `${arquivo.name} passa de 40 MB.`); continue; }
    if (pendentes.length >= 10) { mensagem("erro", "No máximo dez anexos por vez."); break; }
    let nome = arquivo.name;
    if (!nome || nome === "image.png") {  // print colado da área de transferência
      const agora = new Date();
      nome = `print ${agora.toLocaleTimeString("pt-BR").replaceAll(":", "")}.${(arquivo.type.split("/")[1] || "png")}`;
    }
    pendentes.push({ nome, arquivo });
  }
  mostrarAnexos();
  $("texto").focus();
}

function mostrarAnexos() {
  const area = $("anexos");
  area.replaceChildren(...pendentes.map((a, i) => {
    const chip = document.createElement("span");
    chip.className = "chip";
    if (a.arquivo.type.startsWith("image/")) {
      const img = document.createElement("img");
      img.src = URL.createObjectURL(a.arquivo);
      img.alt = "";
      img.onload = () => URL.revokeObjectURL(img.src);
      chip.append(img);
    }
    chip.append(a.nome);
    const tirar = document.createElement("button");
    tirar.type = "button";
    tirar.textContent = "×";
    tirar.setAttribute("aria-label", `Remover ${a.nome}`);
    tirar.onclick = () => { pendentes.splice(i, 1); mostrarAnexos(); };
    chip.append(tirar);
    return chip;
  }));
  area.hidden = !pendentes.length;
}

function base64(arquivo) {
  return new Promise((resolver, falhar) => {
    const leitor = new FileReader();
    leitor.onload = () => resolver(String(leitor.result).split(",")[1] ?? "");
    leitor.onerror = () => falhar(leitor.error);
    leitor.readAsDataURL(arquivo);
  });
}

$("anexar").onclick = () => $("arquivo").click();
$("arquivo").onchange = () => { anexar($("arquivo").files); $("arquivo").value = ""; };
// Ctrl+V com imagem ou arquivo copiado vira anexo; texto colado continua indo para a caixa.
addEventListener("paste", (e) => {
  const arquivos = [...(e.clipboardData?.files ?? [])];
  if (!arquivos.length) return;
  e.preventDefault();
  anexar(arquivos);
});
// Arrastar arquivos para a janela também anexa.
addEventListener("dragover", (e) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); });
addEventListener("drop", (e) => {
  if (!e.dataTransfer?.files.length) return;
  e.preventDefault();
  anexar(e.dataTransfer.files);
});

$("tela").onclick = compartilharTela;
$("microfone").onclick = alternarMicrofone;
$("parar").onclick = parar;
function novaConversa(projeto = null) {
  enviar({ tipo: "nova", projeto });
  pronto = false;
  conversaAtual = null;
  $("mensagens").replaceChildren();
  $("permissoes").replaceChildren();
  atualizar();
}
$("nova").onclick = () => novaConversa();
for (const sugestao of document.querySelectorAll(".sugestoes button")) {
  sugestao.onclick = () => {
    $("texto").value = sugestao.textContent;
    $("formulario").requestSubmit();
  };
}
$("formulario").onsubmit = async (e) => {
  e.preventDefault();
  const texto = $("texto").value.trim();
  if (!texto && !pendentes.length) return;
  saida ??= new AudioContext();
  if (!medidor) { medidor = saida.createAnalyser(); medidor.fftSize = 512; medidor.connect(saida.destination); }
  if (pendentes.length) $("estado").textContent = "Enviando os anexos…";
  const anexos = await Promise.all(pendentes.map(async (a) => ({ nome: a.nome, dados: await base64(a.arquivo) })));
  enviar({ tipo: "texto", texto, anexos });
  $("texto").value = "";
  pendentes = [];
  mostrarAnexos();
};
addEventListener("keydown", async (e) => {
  if (e.key === "Escape" && document.body.classList.contains("historico-aberto")) return fecharHistorico();
  if (e.key === "Escape") return parar();
  if (e.code !== "Space" || e.repeat || e.target.closest("input, button")) return;
  e.preventDefault();
  if (!microfone) return alternarMicrofone();
  espacoPressionado = true;
});
addEventListener("keyup", (e) => {
  if (e.code !== "Space" || !espacoPressionado) return;
  espacoPressionado = false;
  if (gravandoLocal) terminarFala();
});
addEventListener("blur", () => { espacoPressionado = false; });

// ---------- esfera ----------
const tela = $("esfera"), pincel = tela.getContext("2d");
const PONTOS = Array.from({ length: 420 }, (_, i) => {
  const y = 1 - (2 * (i + 0.5)) / 420, r = Math.sqrt(1 - y * y), a = i * 2.39996;
  return [Math.cos(a) * r, y, Math.sin(a) * r];
});
const amostras = new Uint8Array(512);
const semMovimento = matchMedia("(prefers-reduced-motion: reduce)");
let angulo = 0, pulso = 0;

function desenhar() {
  let alvo = maosLivres || falandoUsuario ? nivel : 0;
  if (fontes.size && medidor) {
    medidor.getByteTimeDomainData(amostras);
    let s = 0;
    for (const v of amostras) s += ((v - 128) / 128) ** 2;
    alvo = Math.sqrt(s / amostras.length) * 4;
  }
  pulso += (Math.min(alvo, 1) - pulso) * 0.2;
  if (!semMovimento.matches) angulo += ocupado && !fontes.size ? 0.02 : 0.004;
  const lado = tela.clientWidth * devicePixelRatio;
  if (tela.width !== lado) tela.width = tela.height = lado;
  pincel.clearRect(0, 0, lado, lado);
  const raio = lado * (0.33 + pulso * 0.12), c = Math.cos(angulo), s = Math.sin(angulo);
  pincel.fillStyle = falandoUsuario ? "#e6ecea" : "#e8a34d";
  for (const [x, y, z] of PONTOS) {
    const px = x * c - z * s, frente = (x * s + z * c + 1) / 2;
    pincel.globalAlpha = (0.12 + frente * 0.75) * (pronto ? 1 : 0.35);
    pincel.beginPath();
    pincel.arc(lado / 2 + px * raio, lado / 2 + y * raio, lado * (0.0025 + frente * 0.0045), 0, 7);
    pincel.fill();
  }
  requestAnimationFrame(desenhar);
}

conectar();
atualizar();
desenhar();
