# 🪂 Gubby Dive

**Seu copiloto de tela em tempo real.** O Gubby Dive é um agente de computador
(*Computer Use Agent*) para desktop: ele **vê a sua tela continuamente**, **ouve
e fala** em tempo real, **aponta o caminho com anotações na tela** e, quando você
autoriza, **usa o mouse e o teclado** para resolver a tarefa por você.

Interface em pílula flutuante no estilo **OpenAI Skydive**, rodando em
**Python + PySide6 (Qt 6)**, com **Central Multi-Provedor** (Google, OpenAI,
Anthropic, Groq, OpenRouter, Ollama local e qualquer API personalizada).

![Gubby](assets/gubby_logo.png)

---

## Índice

1. [O que ele faz](#o-que-ele-faz)
2. [Instalação](#instalação)
3. [Sua logo (assets/gubby_logo.png)](#sua-logo)
4. [Central de Configuração](#central-de-configuração)
5. [Barra flutuante estilo Skydive](#barra-flutuante-estilo-skydive)
6. [Atalhos e Kill Switch](#atalhos-e-kill-switch)
7. [Provedores suportados](#provedores-suportados)
8. [Como o Gubby enxerga a tela](#como-o-gubby-enxerga-a-tela)
9. [Arquitetura do projeto](#arquitetura-do-projeto)
10. [Testes](#testes)
11. [Solução de problemas](#solução-de-problemas)
12. [Privacidade](#privacidade)

---

## O que ele faz

| Recurso | Como funciona |
| --- | --- |
| 👁️ **Visão contínua** | Captura a tela com `mss`, compara frames (frame diffing) e só envia a imagem quando algo muda de verdade. |
| 🎙️ **Voz em tempo real** | Microfone com medidor de volume ao vivo. Clique no microfone para conversar (mãos livres) ou **segure** para falar (*push-to-talk*). |
| 🔊 **Fala natural** | Edge TTS grátis (`pt-BR-AntonioNeural` / `pt-BR-FranciscaNeural`), OpenAI TTS, ElevenLabs ou seu próprio endpoint. |
| 🖍️ **Anotações na tela** | Setas, caixas de destaque, círculos pulsantes e legendas em uma camada transparente que **nunca intercepta cliques**. |
| 🖱️ **Controle total** | Muda o modo no botão da pílula: *Guia Visual* (só aponta) ou *Controle Total* (mouse e teclado). |
| 🛑 **Kill switch** | Botão vermelho com quadrado branco, `Esc + Esc`, ou "Interromper tudo" na bandeja: para voz, digitação e ações na hora. |
| 🧠 **Multi-provedor** | Trocar cérebro, ouvido ou voz não muda o agente: tudo passa por um roteador único. |

---

## Instalação

Requisitos: **Python 3.11+** e um desktop com OpenGL (Windows, macOS ou Linux X11).

```bash
git clone <seu-repositorio> Gubby-dive
cd Gubby-dive

python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

### Dependências por sistema

| Sistema | Observações |
| --- | --- |
| **Windows 10/11** | Roda direto. Se o microfone não abrir, permita o acesso em *Configurações → Privacidade → Microfone*. |
| **macOS** | Autorize **Microfone**, **Acessibilidade** e **Gravação de tela** em *Ajustes do Sistema → Privacidade e Segurança* (necessário para `pyautogui` e `mss`). |
| **Linux** | `sudo apt install libgl1 libegl1 libxkbcommon-x11-0 libdbus-1-3 libportaudio2 xdotool` (o `xdotool`/`python3-xlib` ajuda o `pyautogui`). Em **Wayland**, rode com `QT_QPA_PLATFORM=xcb` para a captura e o overlay funcionarem. |

Opcionais (não instalados por padrão):

```bash
pip install faster-whisper    # transcrição 100% local/offline
```

---

## Sua logo

A identidade do app vem de **um único arquivo externo**:

```
assets/gubby_logo.png
```

1. Coloque a imagem nesse caminho (PNG quadrado, ideal ≥ 512 px). Já existe uma
   logo de exemplo aí; substitua pela sua quando quiser.
2. **Troca em 1 clique:** na janela inicial, clique na logo no topo. Um seletor
   de arquivos abre, a imagem é recortada em quadrado e convertida para
   `assets/gubby_logo.png`. O caminho fica salvo em `settings.json`.
3. **Fallback automático:** se o arquivo não existir, o app desenha um emblema
   limpo (paraquedas + “G”) e mostra o aviso *“Logo padrão em uso — clique para
   escolher sua imagem”*.

A mesma imagem é usada no cabeçalho, no ícone da janela, na bandeja do sistema,
no avatar com anel de status da pílula e no mini-botão quando minimizado.
Todos os outros ícones são **SVG vetorial** desenhados em `ui/logos.py` — nenhum
outro arquivo de imagem é necessário.

---

## Central de Configuração

`Gubby Dive — Central de Configuração` abre na inicialização:

### Aba 1 — Cérebro & Visão

Cards clicáveis com as logos vetoriais oficiais:

| Provedor | Modelos | Chave |
| --- | --- | --- |
| **Google Gemini** | `gemini-2.5-flash` (grátis/rápido), `gemini-2.5-pro`, `gemini-2.0-flash-live` | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| **OpenAI** | `gpt-4o`, `gpt-4o-mini`, `computer-use-preview` | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) |
| **Anthropic** | `claude-3-7-sonnet`, `claude-3-5-haiku` | [console.anthropic.com](https://console.anthropic.com/settings/keys) |
| **Groq** | `llama-3.2-90b-vision-preview` (grátis/ultra-rápido), `llama-3.2-11b-vision-preview`, `llama-3.3-70b-versatile` | [console.groq.com/keys](https://console.groq.com/keys) |
| **OpenRouter** | modelos `:free` e pagos | [openrouter.ai/keys](https://openrouter.ai/keys) |
| **Ollama (local)** | lista os modelos instalados via `http://localhost:11434/api/tags` | não precisa |
| **Provedor Personalizado** | Nome, Base URL, API Key, Model ID e formato (`OpenAI Chat Completions`, `OpenAI Responses`, `Anthropic Messages`) | opcional |

Cada card abre um painel com **Modelo**, **API key** (uma chave por provedor,
reaproveitada pela voz) e o botão **Testar conexão** — que faz uma chamada real e
mostra a latência em milissegundos.

### Aba 2 — Estúdio de Voz

* **Modo Realtime · conversa mãos livres:** microfone aberto, detecção de
  silêncio, transcrição, resposta falada e volta a escutar.
* **Entrada (STT):** Groq Whisper, OpenAI Whisper, Whisper Local
  (`faster-whisper`) ou STT personalizado (Base URL).
* **Saída (TTS):** Edge TTS (grátis, `pt-BR-AntonioNeural`,
  `pt-BR-FranciscaNeural`…), OpenAI TTS, ElevenLabs ou TTS personalizado.
* **Testar Voz do Gubby:** sintetiza a frase de apresentação, **toca o áudio** e
  exibe a **latência** da síntese em ms.

Tudo é salvo em `settings.json` a cada alteração — pode fechar a janela sem medo.

#### Saída de áudio com três níveis de fallback

O Gubby nunca fica mudo por falta de uma biblioteca:

1. **Qt Multimedia** (padrão) — toca mp3 e wav com barge-in instantâneo.
2. **Reprodutor de linha de comando** — se o Qt Multimedia não carregar (comum
   em Linux mínimo), ele procura `ffplay`, `mpv`, `afplay`, `mpg123` ou `cvlc`
   no `PATH` e usa o primeiro que existir.
3. **`sounddevice`** — último recurso, só WAV; nesse modo o OpenAI TTS e o TTS
   personalizado passam a pedir `response_format: wav` automaticamente.

Se nenhum dos três existir, a barra mostra um aviso claro e o resto do app
(voz de entrada, tela, roteamento do cérebro) continua funcionando.

---

## Barra flutuante estilo Skydive

Cápsula de 54 px, sempre no topo, arrastável, com vidro translúcido
(`rgba(18, 22, 31, 0.88)` + borda `rgba(255,255,255,0.14)` + sombra suave):

| Elemento | Comportamento |
| --- | --- |
| **Avatar (esquerda)** | Sua logo em círculo de 38 px com anel de status: azul (ocioso), azul pulsando com o volume (ouvindo), laranja girando (pensando/executando). Clique abre a Central. |
| **Compartilhar tela** | Escolhe qual monitor o Gubby vê, pausa/retoma a visão. Ponto verde = visão ativa. |
| **Modo** | *Guia* ↔ *Controle* (pill toggle animado). |
| **Prompt** | `Pergunte ou peça algo ao Gubby...` — expande suavemente no foco, `Enter` envia. |
| **Microfone** | Clique = conversa mãos livres · **segure** = push-to-talk. Ao ativar, surgem **5 barras de espectro ao vivo**. |
| **Enviar** | Círculo azul-céu com seta ↑, vira laranja no hover. |
| **Parar** | Quadrado branco em vermelho coral; aparece sempre que o Gubby fala, pensa ou age. |
| **Engrenagem / Recolher** | Reabre a Central / minimiza a pílula deixando só a logo flutuando no canto. |

Abaixo da cápsula desliza o **drawer de transcrição**: mostra o que você disse,
o que o Gubby respondeu, avisos de erro e os botões **`Permitir (Enter)`** e
**`Recusar (Esc)`** antes de qualquer ação no computador.

---

## Atalhos e Kill Switch

| Atalho | Ação |
| --- | --- |
| `Enter` | Enviar o prompt |
| `Esc` | Fechar o drawer / recusar a ação pendente |
| **`Esc` `Esc`** | **Kill switch global** (funciona mesmo com outro app em foco) |
| `Ctrl + Space` | Ir para o campo de prompt |
| `Ctrl + M` | Alternar Guia ↔ Controle |

O kill switch cancela a requisição em andamento, para a fala, cancela a gravação,
aborta gestos do mouse e limpa as anotações. Depois dele, o controle de
mouse/teclado só volta quando você reativar o **Modo Controle**.

---

## Provedores suportados

| Tipo | Endpoints usados |
| --- | --- |
| Google | `POST /v1beta/models/{model}:generateContent` (imagem em `inline_data`) |
| OpenAI / Groq / OpenRouter / Custom | `POST /v1/chat/completions` (imagem em `image_url` data URL) |
| OpenAI Responses (custom) | `POST /v1/responses` |
| Anthropic | `POST /v1/messages` (imagem em `source` base64) |
| Ollama | `POST /api/chat` (imagem em `images[]`) + `GET /api/tags` |
| STT | `POST /v1/audio/transcriptions` (Groq, OpenAI, custom) ou `faster-whisper` local |
| TTS | Edge TTS (WebSocket), `POST /v1/audio/speech` (OpenAI/custom), ElevenLabs `text-to-speech/{voice}` |

> **Modelos “live”:** `gemini-2.0-flash-live` é usado pelo modo conversa do app;
> as chamadas de texto caem automaticamente para `gemini-2.0-flash`, porque a
> API Live oficial é um WebSocket binário. O restante do pipeline (STT → LLM →
> TTS) é real e roda com qualquer provedor escolhido.

---

## Como o Gubby enxerga a tela

1. A thread de captura (`core/vision_control.py`) tira frames a até **60 FPS**
   com `mss`.
2. Cada frame é reduzido a uma grade 64×36 e comparado com o anterior
   (`core/frame_diff.py`). Se a diferença ficar abaixo do limiar, o frame é
   descartado — menos tokens, menos custo, mais velocidade.
3. Frames relevantes viram **JPEG** (qualidade e largura máxima configuráveis em
   `settings.json`) e são enviados junto com a pergunta.
4. A resposta pode trazer um bloco JSON com `annotations` (setas, caixas,
   círculos, legendas) e `actions` (mouse/teclado). O agente desenha as
   anotações no overlay e, no **Modo Controle**, pede sua confirmação antes de
   executar o plano — clique seguro, coordenadas limitadas à tela e regiões da
   própria interface do Gubby bloqueadas.

---

## Arquitetura do projeto

```
Gubby-dive/
├── main.py                     # boot, bandeja, kill switch, ligação UI ⇄ agente
├── requirements.txt
├── settings.json               # criado na 1ª execução (contém suas chaves)
├── assets/
│   ├── gubby_logo.png          # A SUA LOGO (único arquivo de imagem)
│   └── README.md
├── config/
│   └── settings_manager.py     # JSON atômico, defaults, chaves por provedor
├── core/
│   ├── agent.py                # orquestra ver → pensar → falar → agir
│   ├── action_parser.py        # extrai o bloco JSON de ações/anotações
│   ├── async_bus.py            # loop asyncio + sinais Qt (nunca trava a UI)
│   ├── catalog.py              # catálogo de modelos, vozes e provedores
│   ├── frame_diff.py           # frame diffing em numpy
│   ├── llm_router.py           # 7 provedores + teste de conexão
│   ├── vision_control.py       # captura mss, monitores, pyautogui seguro
│   └── voice_router.py         # STT/TTS, microfone e player com barge-in
├── ui/
│   ├── asset_loader.py         # logo circular nítida + fallback + avatar
│   ├── floating_bar.py         # cápsula Skydive, drawer, mini logo
│   ├── hub_window.py           # Central de Modelos e Voz
│   ├── logos.py                # logos das empresas + ícones (SVG inline)
│   ├── overlay.py              # camada click-through de anotações
│   ├── theme.py                # paleta, fontes, geometria e QSS
│   └── widgets.py              # botões, toggle, waveform, cards, switch
└── tests/
    └── test_logic.py           # 20 testes headless (HTTP simulado)
```

Flags de desenvolvimento:

```bash
python main.py --bar-only      # abre direto a pílula (sem a Central)
python main.py --demo-overlay  # desenha anotações de exemplo na tela
python main.py --reset         # apaga settings.json e recomeça
```

---

## Testes

```bash
python tests/test_logic.py     # 20 testes sem Qt, sem rede
python tests/test_ui_smoke.py  # 8 testes de UI na plataforma offscreen
```

`tests/test_logic.py` cobre persistência de settings (incluindo arquivo
corrompido), catálogo de modelos/vozes, parser de ações, divisão de frases para
TTS, frame diffing, formato exato das requisições de **cada** provedor (via
`httpx.MockTransport`), erros amigáveis, restauração de chaves após o teste de
conexão, TTS/STT personalizados e mensagens de erro de voz.

`tests/test_ui_smoke.py` sobe os widgets de verdade (`QT_QPA_PLATFORM=offscreen`)
e verifica: os 7 provedores de cérebro + 4 de STT + 4 de TTS constroem o painel
e persistem os valores, campos do provedor personalizado, erro amigável sem
chave, alternância Guia/Controle, atalhos do microfone (clique e push-to-talk),
`Permitir`/`Recusar` no cartão de confirmação, recolher/restaurar a cápsula,
confirmação adiada até o fim da fala, execução das ações e o kill switch
descartando uma resposta que chega atrasada. Se o Qt não iniciar na máquina, o
arquivo avisa e sai com código 0 — seguro para rodar em CI.

---

## Solução de problemas

| Sintoma | Solução |
| --- | --- |
| `ImportError: libGL.so.1` (Linux) | `sudo apt install libgl1 libegl1 libxkbcommon-x11-0` |
| Janela sem som | `pip install edge-tts` e verifique a saída do sistema. Linux: `sudo apt install libpulse0 ffmpeg` (traz o `ffplay`) ou `sudo apt install mpv`. O app avisa quando não encontra nenhum reprodutor. |
| Microfone não abre | `pip install sounddevice numpy` e confira as permissões do sistema; no Linux instale `libportaudio2`. |
| `pyautogui` não se move | macOS: libere **Acessibilidade**; Linux: instale `xdotool` e rode em X11 (`QT_QPA_PLATFORM=xcb`). |
| Tela preta na captura | Em Wayland puro, use `QT_QPA_PLATFORM=xcb`; monitores protegidos (DRM) não podem ser capturados. |
| Ollama não lista modelos | `ollama serve` rodando e `ollama pull llama3.2-vision`. |
| Transcrição local falha | `pip install faster-whisper` (baixa o modelo na primeira execução). |
| Latência alta | Prefira `gemini-2.5-flash`, `groq` ou `llama-3.2-11b-vision`; reduza `vision.max_width`/`jpeg_quality`. |

---

## Privacidade

* As chaves e preferências ficam **apenas** em `settings.json`, na pasta do
  projeto (já ignorado pelo Git).
* Os frames da tela só saem da máquina quando você faz uma pergunta e a visão
  está ativa — e apenas para o provedor que você escolheu. Com **Ollama** e
  **Whisper Local**, nada sai do computador.
* O Gubby **nunca** age no mouse/teclado sem o Modo Controle e a confirmação
  `Permitir` — e o kill switch (`Esc` `Esc`) interrompe tudo imediatamente.

---

Feito com PySide6, café e um coelho de paraquedas. 🐰🪂
