"""Módulo unificado de chamadas Azure OpenAI (Whisper + LLM).

Centraliza a configuração e os clientes para:
- Transcrição de áudio via Whisper
- Refinamento de texto via LLM (GPT)

Configuração via .env no mesmo diretório deste arquivo.
"""

import os
import sys
from typing import Optional

from openai import AzureOpenAI

# ---------------------------------------------------------------------------
# Leitura do .env
# ---------------------------------------------------------------------------

_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def _env(key: str, default: Optional[str] = None) -> Optional[str]:
    """Retorna variável de ambiente (os.environ) com fallback pro .env local."""
    val = os.environ.get(key)
    if val:
        return val
    if not os.path.exists(_ENV_PATH):
        return default
    with open(_ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                return v.strip() or default
    return default


# ---------------------------------------------------------------------------
# Cliente Whisper (transcrição de áudio)
# ---------------------------------------------------------------------------

_whisper_endpoint = _env("WHISPER_AZURE_ENDPOINT")
_whisper_key = _env("WHISPER_AZURE_KEY")
_whisper_api_version = _env("WHISPER_AZURE_API_VERSION", "2024-02-15-preview")
_whisper_model: str = _env("WHISPER_MODEL", "whisper-1") or "whisper-1"

whisper_client: Optional[AzureOpenAI] = None
if _whisper_endpoint and _whisper_key:
    whisper_client = AzureOpenAI(
        azure_endpoint=_whisper_endpoint,
        api_version=_whisper_api_version,
        api_key=_whisper_key,
        timeout=3000,
    )
else:
    print("[WARN] WHISPER_AZURE_ENDPOINT/KEY não configurados — transcrição indisponível")


def transcrever_audio(mp3_path: str) -> str:
    """Transcreve arquivo de áudio via Azure OpenAI Whisper.

    Args:
        mp3_path: Caminho para o arquivo MP3.

    Returns:
        Texto transcrito.

    Raises:
        RuntimeError: Se o cliente Whisper não estiver configurado.
    """
    if whisper_client is None:
        raise RuntimeError(
            "Cliente Whisper não configurado. "
            "Verifique WHISPER_AZURE_ENDPOINT e WHISPER_AZURE_KEY no .env"
        )
    with open(mp3_path, "rb") as audio_file:
        transcript = whisper_client.audio.transcriptions.create(
            model=_whisper_model,
            file=audio_file,
            language="pt",
        )
    return str(transcript.text)


# ---------------------------------------------------------------------------
# Cliente LLM (refinamento de texto)
# ---------------------------------------------------------------------------

_llm_endpoint = _env("LLM_AZURE_ENDPOINT")
_llm_key = _env("LLM_AZURE_KEY")
_llm_api_version = _env("LLM_AZURE_API_VERSION", "2024-12-01-preview")
_llm_model: str = _env("LLM_MODEL", "gpt-4.1-mini") or "gpt-4.1-mini"
_llm_refine_enabled = (_env("LLM_REFINE_ENABLED", "false") or "false").lower() == "true"

llm_client: Optional[AzureOpenAI] = None
if _llm_endpoint and _llm_key:
    llm_client = AzureOpenAI(
        azure_endpoint=_llm_endpoint,
        api_version=_llm_api_version,
        api_key=_llm_key,
        timeout=30,
    )
else:
    if _llm_refine_enabled:
        print("[WARN] LLM_AZURE_ENDPOINT/KEY não configurados — refinamento desabilitado")
        _llm_refine_enabled = False

_REFINE_SYSTEM_PROMPT = (
    "Voce recebe uma transcricao de audio em portugues. "
    "Corrija pontuacao, acentuacao e coesao. "
    "Mantenha o conteudo original intacto. "
    "Nao adicione nem remova informacao. "
    "Retorne apenas o texto corrigido."
)


def refinar_texto(text: str) -> str:
    """Refina transcrição com LLM (pontuação, acentuação, coesão).

    Retorna o texto original se o refinamento estiver desabilitado,
    não configurado, ou se a LLM retornar vazio.
    """
    if not _llm_refine_enabled or llm_client is None:
        return text

    print("[LLM] Refinando texto...")
    response = llm_client.chat.completions.create(
        model=_llm_model,
        messages=[
            {"role": "system", "content": _REFINE_SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        temperature=0.2,
        max_tokens=2048,
    )
    refined = (response.choices[0].message.content or "").strip()
    if not refined:
        print("[WARN] LLM retornou vazio, usando texto original")
        return text
    print("[LLM] Texto refinado com sucesso")
    return refined


# ---------------------------------------------------------------------------
# CLI para teste standalone
# ---------------------------------------------------------------------------


def main() -> None:
    if len(sys.argv) < 3:
        print("Uso:")
        print("  python azure_openai.py transcrever <arquivo_de_audio>")
        print("  python azure_openai.py refinar <texto>")
        sys.exit(1)

    comando = sys.argv[1]

    if comando == "transcrever":
        audio_file = sys.argv[2]
        try:
            texto = transcrever_audio(audio_file)
            print(f"Transcrição: {texto}")
        except Exception as e:
            print(f"Erro ao transcrever: {e}")
            sys.exit(1)

    elif comando == "refinar":
        texto = " ".join(sys.argv[2:])
        print(f"Original: {texto}")
        try:
            refinado = refinar_texto(texto)
            print(f"Refinado: {refinado}")
        except Exception as e:
            print(f"Erro ao refinar: {e}")
            sys.exit(1)

    else:
        print(f"Comando desconhecido: {comando}")
        print("Use 'transcrever' ou 'refinar'")
        sys.exit(1)


if __name__ == "__main__":
    main()
