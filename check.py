"""Verificacao de pre-requisitos para o gravador.

Pode ser executado standalone (python check.py) ou importado
pelo app.py para validar antes de iniciar.

Retorna exit code 0 se tudo OK, 1 se algum erro critico.
"""

import grp
import os
import shutil
import subprocess
import sys
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# Caminho do .env (mesmo diretorio deste script)
# ---------------------------------------------------------------------------

_DIR = os.path.dirname(os.path.abspath(__file__))
_ENV_PATH = os.path.join(_DIR, ".env")


def _read_env(key: str) -> Optional[str]:
    """Le valor do .env local (sem depender de dotenv)."""
    val = os.environ.get(key)
    if val:
        return val
    if not os.path.exists(_ENV_PATH):
        return None
    with open(_ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                return v.strip() or None
    return None


# ---------------------------------------------------------------------------
# Resultado de cada checagem
# ---------------------------------------------------------------------------

# (ok, descricao, correcao_se_falhou)
CheckResult = Tuple[bool, str, Optional[str]]

OBRIGATORIO = "OBRIGATORIO"
OPCIONAL = "OPCIONAL"


# ---------------------------------------------------------------------------
# Checagens individuais
# ---------------------------------------------------------------------------


def check_binary(name: str) -> CheckResult:
    """Verifica se um binario esta no PATH."""
    path = shutil.which(name)
    if path:
        return (True, f"'{name}' encontrado: {path}", None)
    return (
        False,
        f"'{name}' nao encontrado no PATH",
        f"Instale o '{name}'. Consulte a documentacao do projeto.",
    )


def check_ffmpeg_libmp3lame() -> CheckResult:
    """Verifica se ffmpeg esta no PATH e tem suporte a libmp3lame."""
    path = shutil.which("ffmpeg")
    if not path:
        return (
            False,
            "'ffmpeg' nao encontrado no PATH",
            "Instale o ffmpeg: sudo apt install ffmpeg",
        )
    try:
        result = subprocess.run(
            ["ffmpeg", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if "libmp3lame" in result.stdout:
            return (True, f"'ffmpeg' encontrado com libmp3lame: {path}", None)
        return (
            False,
            "'ffmpeg' encontrado mas SEM suporte a libmp3lame",
            "Instale ffmpeg com suporte a MP3: sudo apt install ffmpeg libmp3lame0",
        )
    except Exception as exc:
        return (False, f"Erro ao verificar ffmpeg: {exc}", None)


def check_user_in_input_group() -> CheckResult:
    """Verifica se o usuario atual esta no grupo 'input'."""
    username = os.environ.get("USER") or os.environ.get("LOGNAME", "")
    try:
        input_group = grp.getgrnam("input")
    except KeyError:
        return (
            False,
            "Grupo 'input' nao existe no sistema",
            "Crie o grupo: sudo groupadd input",
        )

    # Checa membros do grupo + grupo primario do usuario
    uid = os.getuid()
    user_gids = os.getgroups()
    if input_group.gr_gid in user_gids or username in input_group.gr_mem:
        return (True, f"Usuario '{username}' esta no grupo 'input'", None)
    return (
        False,
        f"Usuario '{username}' NAO esta no grupo 'input'",
        f"Adicione com: sudo usermod -aG input {username}\n"
        f"  Depois faca logout/login (ou reinicie) para aplicar.",
    )


def check_input_device_access() -> CheckResult:
    """Verifica se o dispositivo de input configurado existe e eh legivel."""
    device = _read_env("INPUT_DEVICE")
    if not device:
        # Nao configurado ainda — nao eh erro critico aqui, o app vai perguntar
        return (
            True,
            "INPUT_DEVICE nao configurado (o app vai perguntar na primeira execucao)",
            None,
        )
    if not os.path.exists(device):
        return (
            False,
            f"Dispositivo '{device}' nao existe",
            f"Verifique o valor de INPUT_DEVICE no .env.\n"
            f"  Liste dispositivos disponiveis: cat /proc/bus/input/devices",
        )
    if not os.access(device, os.R_OK):
        return (
            False,
            f"Sem permissao de leitura em '{device}'",
            f"Verifique se voce esta no grupo 'input': sudo usermod -aG input $USER\n"
            f"  Depois faca logout/login para aplicar.",
        )
    return (True, f"Dispositivo '{device}' acessivel", None)


def check_env_file() -> CheckResult:
    """Verifica se o arquivo .env existe."""
    if os.path.exists(_ENV_PATH):
        return (True, f"Arquivo .env encontrado: {_ENV_PATH}", None)
    return (
        False,
        "Arquivo .env nao encontrado",
        f"Copie o exemplo: cp .env.example .env\n"
        f"  Depois preencha as variaveis necessarias.",
    )


def check_whisper_config() -> CheckResult:
    """Verifica se as credenciais do Whisper estao configuradas."""
    endpoint = _read_env("WHISPER_AZURE_ENDPOINT")
    key = _read_env("WHISPER_AZURE_KEY")
    if endpoint and key:
        return (True, "Credenciais Whisper (WHISPER_AZURE_ENDPOINT/KEY) configuradas", None)
    missing = []
    if not endpoint:
        missing.append("WHISPER_AZURE_ENDPOINT")
    if not key:
        missing.append("WHISPER_AZURE_KEY")
    return (
        False,
        f"Credenciais Whisper faltando: {', '.join(missing)}",
        f"Configure no .env: {', '.join(missing)}",
    )


def check_llm_config() -> CheckResult:
    """Verifica credenciais LLM (so se refinamento estiver habilitado)."""
    enabled = (_read_env("LLM_REFINE_ENABLED") or "false").lower() == "true"
    if not enabled:
        return (True, "Refinamento LLM desabilitado (LLM_REFINE_ENABLED != true)", None)
    endpoint = _read_env("LLM_AZURE_ENDPOINT")
    key = _read_env("LLM_AZURE_KEY")
    if endpoint and key:
        return (True, "Credenciais LLM (LLM_AZURE_ENDPOINT/KEY) configuradas", None)
    missing = []
    if not endpoint:
        missing.append("LLM_AZURE_ENDPOINT")
    if not key:
        missing.append("LLM_AZURE_KEY")
    return (
        False,
        f"Refinamento habilitado mas credenciais LLM faltando: {', '.join(missing)}",
        f"Configure no .env: {', '.join(missing)}\n"
        f"  Ou desabilite: LLM_REFINE_ENABLED=false",
    )


def check_wayland_display() -> CheckResult:
    """Verifica se WAYLAND_DISPLAY esta definida."""
    val = os.environ.get("WAYLAND_DISPLAY")
    if val:
        return (True, f"WAYLAND_DISPLAY={val}", None)
    return (
        False,
        "WAYLAND_DISPLAY nao definida",
        "Este programa precisa rodar em uma sessao Wayland.\n"
        "  Se estiver usando X11, wtype e wl-copy nao vao funcionar.",
    )


def check_python_module(module_name: str, package_name: Optional[str] = None) -> CheckResult:
    """Verifica se um modulo Python esta instalado."""
    pkg = package_name or module_name
    try:
        __import__(module_name)
        return (True, f"Modulo Python '{module_name}' instalado", None)
    except ImportError:
        return (
            False,
            f"Modulo Python '{module_name}' nao encontrado",
            f"Instale com: pip install {pkg}",
        )


def check_audio_device() -> CheckResult:
    """Verifica se ha dispositivo de audio (input e output) disponivel."""
    try:
        import sounddevice as sd
    except ImportError:
        return (False, "sounddevice nao instalado (nao foi possivel verificar audio)", None)

    errors = []

    try:
        input_dev = sd.query_devices(kind="input")
        if input_dev:
            input_name = input_dev.get("name", "desconhecido") if isinstance(input_dev, dict) else "ok"
        else:
            errors.append("Nenhum dispositivo de entrada de audio encontrado")
    except Exception as exc:
        errors.append(f"Erro ao consultar dispositivo de entrada: {exc}")

    try:
        output_dev = sd.query_devices(kind="output")
        if output_dev:
            output_name = output_dev.get("name", "desconhecido") if isinstance(output_dev, dict) else "ok"
        else:
            errors.append("Nenhum dispositivo de saida de audio encontrado")
    except Exception as exc:
        errors.append(f"Erro ao consultar dispositivo de saida: {exc}")

    if errors:
        return (
            False,
            "; ".join(errors),
            "Verifique se ha microfone e saida de audio conectados e configurados.",
        )
    return (True, "Dispositivos de audio (entrada e saida) disponiveis", None)


# ---------------------------------------------------------------------------
# Execucao de todas as checagens
# ---------------------------------------------------------------------------


def run_all_checks() -> bool:
    """Executa todas as checagens e imprime o relatorio.

    Returns:
        True se nenhum erro critico (obrigatorio) encontrado, False caso contrario.
    """
    # (nivel, funcao_de_checagem)
    checks: List[Tuple[str, callable]] = [
        # --- Binarios ---
        (OBRIGATORIO, lambda: check_binary("input-emulator")),
        (OBRIGATORIO, check_ffmpeg_libmp3lame),
        (OPCIONAL, lambda: check_binary("wtype")),
        (OPCIONAL, lambda: check_binary("wl-copy")),
        (OPCIONAL, lambda: check_binary("wl-paste")),
        # --- Permissoes ---
        (OBRIGATORIO, check_user_in_input_group),
        (OBRIGATORIO, check_input_device_access),
        # --- Ambiente ---
        (OPCIONAL, check_wayland_display),
        # --- Configuracao ---
        (OBRIGATORIO, check_env_file),
        (OBRIGATORIO, check_whisper_config),
        (OPCIONAL, check_llm_config),
        # --- Modulos Python ---
        (OBRIGATORIO, lambda: check_python_module("numpy")),
        (OBRIGATORIO, lambda: check_python_module("sounddevice")),
        (OBRIGATORIO, lambda: check_python_module("soundfile")),
        (OBRIGATORIO, lambda: check_python_module("evdev")),
        (OBRIGATORIO, lambda: check_python_module("openai")),
        # --- Hardware ---
        (OBRIGATORIO, check_audio_device),
    ]

    print("=" * 60)
    print("  VERIFICACAO DE PRE-REQUISITOS")
    print("=" * 60)

    has_critical_failure = False
    failures: List[Tuple[str, str, str]] = []  # (nivel, descricao, correcao)

    for nivel, check_fn in checks:
        try:
            ok, descricao, correcao = check_fn()
        except Exception as exc:
            ok = False
            descricao = f"Erro inesperado: {exc}"
            correcao = None

        if ok:
            tag = "OK"
            print(f"  [{tag}]  {descricao}")
        else:
            if nivel == OBRIGATORIO:
                tag = "ERRO"
                has_critical_failure = True
            else:
                tag = "AVISO"
            print(f"  [{tag}] {descricao}")
            if correcao:
                failures.append((nivel, descricao, correcao))

    print("=" * 60)

    if failures:
        print()
        print("PROBLEMAS ENCONTRADOS:")
        print("-" * 60)
        for nivel, descricao, correcao in failures:
            marcador = "ERRO" if nivel == OBRIGATORIO else "AVISO"
            print(f"\n  [{marcador}] {descricao}")
            for linha in correcao.split("\n"):
                print(f"    -> {linha}")
        print()

    if has_critical_failure:
        print("RESULTADO: Falha em pre-requisitos obrigatorios.")
        print("Corrija os erros acima antes de executar o gravador.")
        return False

    print("RESULTADO: Todos os pre-requisitos atendidos.")
    return True


# ---------------------------------------------------------------------------
# CLI standalone
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    ok = run_all_checks()
    sys.exit(0 if ok else 1)
