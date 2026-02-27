# dita.ai

**Dite, e o texto aparece.** Ferramenta push-to-talk de ditado por voz para Linux/Wayland.

Segure um atalho de teclado, fale no microfone, solte — e o texto transcrito é digitado automaticamente na janela ativa. Simples assim.

---

## Como funciona

```
🎙️ Fala → 🔴 Gravação → 🔄 Whisper (STT) → ✨ GPT (refinamento) → ⌨️ Texto digitado
```

1. Você segura **Ctrl + Alt + Shift** e fala
2. O áudio é capturado do microfone em tempo real
3. Ao soltar as teclas, o áudio é convertido para MP3 e enviado ao **Azure OpenAI Whisper**
4. Opcionalmente, o texto passa por um **LLM (GPT)** que corrige pontuação, acentos e coerência
5. O texto final é digitado na janela que estiver em foco

---

## Pré-requisitos

### Sistema

- **Linux** com **Wayland** (testado em ambientes com wlroots/GNOME Wayland)
- Usuário no grupo `input` (para leitura de eventos do teclado)

### Binários externos

| Binário | Obrigatório | Para que serve |
|---|---|---|
| `input-emulator` | Sim | Teclado virtual para digitar texto |
| `ffmpeg` (com `libmp3lame`) | Sim | Conversão WAV → MP3 |
| `wtype` | Não* | Digitação nativa no Wayland |
| `wl-copy` / `wl-paste` | Não* | Fallback via clipboard |

> \* Pelo menos um método de digitação (`wtype` ou `wl-copy`) deve estar disponível.

### Credenciais

- Endpoint e chave do **Azure OpenAI** para o modelo Whisper
- Endpoint e chave do **Azure OpenAI** para o modelo GPT (opcional, se quiser refinamento)

---

## Instalação

```bash
git clone <repo-url> dita.ai
cd dita.ai

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edite o .env com suas credenciais e configurações
```

---

## Configuração

Edite o arquivo `.env` na raiz do projeto:

| Variável | Descrição | Exemplo |
|---|---|---|
| `INPUT_DEVICE` | Caminho do dispositivo de teclado | `/dev/input/event4` |
| `WHISPER_AZURE_ENDPOINT` | Endpoint do Azure OpenAI (Whisper) | `https://xxx.openai.azure.com/` |
| `WHISPER_AZURE_KEY` | Chave de API do Whisper | — |
| `WHISPER_AZURE_API_VERSION` | Versão da API | `2024-02-15-preview` |
| `WHISPER_MODEL` | Modelo de transcrição | `whisper-1` |
| `LLM_AZURE_ENDPOINT` | Endpoint do Azure OpenAI (GPT) | `https://xxx.openai.azure.com/` |
| `LLM_AZURE_KEY` | Chave de API do LLM | — |
| `LLM_AZURE_API_VERSION` | Versão da API | `2024-12-01-preview` |
| `LLM_MODEL` | Modelo de refinamento | `gpt-4.1-mini` |
| `LLM_REFINE_ENABLED` | Ativar refinamento por LLM | `true` / `false` |

Se `INPUT_DEVICE` não for definido, o programa lista os teclados detectados e pede para você escolher na primeira execução.

---

## Uso

```bash
# Execução padrão (roda verificação de pré-requisitos)
python app.py

# Especificar dispositivo de teclado
python app.py --device /dev/input/event4

# Pular verificação de pré-requisitos
python app.py --skip-check
```

### Atalhos de teclado

| Atalho | Ação |
|---|---|
| **Ctrl + Alt + Shift** (segurar) | Inicia gravação |
| **Ctrl + Alt + Shift** (soltar) | Para gravação e processa o áudio |
| **Ctrl + Alt + Esc** | Encerra o programa |

---

## Feedback sonoro

O dita.ai usa beeps para indicar o que está acontecendo:

| Som | Significado |
|---|---|
| Beep agudo (880 Hz) | Gravação iniciada — pode falar |
| Beep grave (440 Hz) | Gravação finalizada — processando |
| Beeps intermitentes | Transcrevendo / refinando (aguarde) |
| Beep duplo grave (220 Hz) | Erro no processamento |

---

## Verificação do sistema

O dita.ai inclui um verificador de pré-requisitos que roda automaticamente na inicialização. Ele checa binários, permissões, variáveis de ambiente, dispositivos de áudio e módulos Python. Para rodar manualmente:

```bash
python check.py
```

---

## Estrutura do projeto

```
.
├── app.py             # Aplicação principal (gravação, hotkeys, pipeline)
├── azure_openai.py    # Integração com Azure OpenAI (Whisper + GPT)
├── check.py           # Verificação de pré-requisitos do sistema
├── requirements.txt   # Dependências Python
├── .env.example       # Template de configuração
└── .env               # Configuração local (não versionado)
```
