import argparse
import datetime as dt
import os
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Dict, Optional, Set

import numpy as np
import sounddevice as sd
import soundfile as sf
from evdev import InputDevice, ecodes, list_devices


PUSH_TO_TALK: Set[str] = {"ctrl", "alt", "shift"}
KILL_SWITCH: Set[str] = {"ctrl", "alt", "esc"}

MIN_AUDIO_DURATION: float = 0.2  # seconds – Whisper rejects < 0.1s


def play_beep(frequency: float = 440, duration: float = 0.1, repeats: int = 1) -> None:
    """Toca um beep sintetizado via numpy + sounddevice."""
    sr = 22050
    t = np.linspace(0, duration, int(sr * duration), endpoint=False)
    wave = (np.sin(2 * np.pi * frequency * t) * 0.3 * 32767).astype(np.int16)
    for i in range(repeats):
        sd.play(wave, samplerate=sr)
        sd.wait()
        if i < repeats - 1:
            time.sleep(0.05)


def beep_start() -> None:
    """Beep agudo curto – inicio de gravacao."""
    play_beep(880, 0.1)


def beep_stop() -> None:
    """Beep grave curto – fim de gravacao."""
    play_beep(440, 0.15)


def beep_error() -> None:
    """Beep duplo grave – erro."""
    play_beep(220, 0.12, repeats=2)


class IntermittentBeep:
    """Toca beeps intermitentes com frequencia ascendente em thread separada.

    Uso como context manager:
        with IntermittentBeep(400, 800, 50, interval=0.7):
            # operacao demorada – beeps tocam em background
    """

    def __init__(
        self,
        freq_start: float,
        freq_end: float,
        freq_step: float,
        duration: float = 0.08,
        interval: float = 0.7,
    ) -> None:
        self.freq_start = freq_start
        self.freq_end = freq_end
        self.freq_step = freq_step
        self.duration = duration
        self.interval = interval
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        freq = self.freq_start
        while not self._stop_event.is_set():
            play_beep(freq, self.duration)
            freq += self.freq_step
            if freq > self.freq_end:
                freq = self.freq_start
            self._stop_event.wait(self.interval)

    def __enter__(self) -> "IntermittentBeep":
        self.start()
        return self

    def __exit__(self, *args) -> None:
        self.stop()


class AudioRecorder:
    def __init__(self, samplerate: int = 16000, channels: int = 1) -> None:
        self.samplerate = samplerate
        self.channels = channels
        self.frames: list[np.ndarray] = []
        self.stream: Optional[sd.InputStream] = None
        self._ready = threading.Event()

    def _callback(self, indata, frames, time_info, status) -> None:
        if status:
            print(f"[WARN] Audio status: {status}")
        self.frames.append(indata.copy())
        if not self._ready.is_set():
            self._ready.set()

    def start(self) -> None:
        self.frames = []
        self._ready.clear()
        self.stream = sd.InputStream(
            samplerate=self.samplerate,
            channels=self.channels,
            dtype="int16",
            callback=self._callback,
        )
        if self.stream is None:
            raise RuntimeError("Failed to create audio stream")
        self.stream.start()

    def wait_ready(self, timeout: float = 2.0) -> bool:
        """Bloqueia ate o primeiro buffer de audio chegar no callback."""
        return self._ready.wait(timeout=timeout)

    def stop(self) -> np.ndarray:
        if not self.stream:
            return np.array([], dtype=np.int16)
        self.stream.stop()
        self.stream.close()
        self.stream = None
        if not self.frames:
            return np.array([], dtype=np.int16)
        return np.concatenate(self.frames, axis=0)


def timestamp_name() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H-%M-%S")


def write_wav(data: np.ndarray, samplerate: int) -> str:
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    sf.write(path, data, samplerate)
    return path


def run_input_emulator(args: list[str], timeout: float = 5.0) -> None:
    cmd = ["input-emulator"] + args
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"input-emulator error: {result.stderr.strip()}")


def start_kbd() -> None:
    run_input_emulator(["start", "kbd"])
    print("[KBD] input-emulator kbd started")


def stop_kbd() -> None:
    try:
        run_input_emulator(["stop", "kbd"], timeout=2.0)
    except Exception:
        pass


def type_text(text: str) -> None:
    # 1. Tentar wtype (Wayland nativo, UTF-8 completo)
    wtype_path = shutil.which("wtype")
    if wtype_path:
        print(f"[TYPE] wtype encontrado: {wtype_path}")
        result = subprocess.run(
            ["wtype", text], capture_output=True, text=True, check=False
        )
        if result.returncode == 0:
            print("[TYPE] wtype executou com sucesso")
            return
        print(f"[TYPE] wtype falhou (rc={result.returncode}): {result.stderr.strip()}")
    else:
        print("[TYPE] wtype nao encontrado no PATH")

    # 2. Tentar wl-copy + Ctrl+V via input-emulator (clipboard, suporta acentos)
    wlcopy_path = shutil.which("wl-copy")
    if wlcopy_path:
        print(f"[TYPE] wl-copy encontrado: {wlcopy_path}, usando clipboard + Ctrl+V")
        print(f"[TYPE] WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', 'NOT SET')}")
        proc = subprocess.Popen(
            ["wl-copy", "--", text],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        time.sleep(0.3)
        exit_code = proc.poll()
        print(f"[TYPE] wl-copy lancado (pid={proc.pid}, poll={exit_code})")
        if exit_code is None or exit_code == 0:
            # verificar clipboard
            verify = subprocess.run(
                ["wl-paste"], capture_output=True, text=True, check=False
            )
            print(f"[TYPE] clipboard verificado: '{verify.stdout.strip()[:80]}'")
            try:
                run_input_emulator(["kbd", "keydown", "ctrl"])
                time.sleep(0.05)
                run_input_emulator(["kbd", "keydown", "shift"])
                time.sleep(0.05)
                run_input_emulator(["kbd", "key", "v"])
                time.sleep(0.05)
                run_input_emulator(["kbd", "keyup", "shift"])
                time.sleep(0.05)
                run_input_emulator(["kbd", "keyup", "ctrl"])
                print("[TYPE] Ctrl+Shift+V executado com sucesso")
                # dar tempo pro paste consumir antes de matar o wl-copy
                time.sleep(0.3)
                proc.terminate()
                print("[TYPE] wl-copy terminado")
                return
            except Exception as exc:
                print(f"[TYPE] Ctrl+V falhou: {exc}")
                proc.terminate()
        else:
            stderr = proc.stderr.read().decode().strip() if proc.stderr else ""
            print(f"[TYPE] wl-copy morreu (rc={exit_code}): {stderr}")
    else:
        print("[TYPE] wl-copy nao encontrado no PATH")

    # 3. Fallback final: input-emulator kbd type (sem acentos)
    print("[TYPE] Fallback: input-emulator kbd type (acentos podem nao funcionar)")
    run_input_emulator(["kbd", "type", text])
    print("[TYPE] input-emulator kbd type executou")


def convert_to_mp3(wav_path: str, mp3_path: str) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        wav_path,
        "-codec:a",
        "libmp3lame",
        "-qscale:a",
        "4",
        mp3_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed: {result.stderr.strip() or result.stdout.strip()}"
        )


def transcribe_audio(mp3_path: str) -> str:
    try:
        from azure_openai import transcrever_audio
    except Exception as exc:
        raise RuntimeError(f"Failed to import azure_openai: {exc}")
    return transcrever_audio(mp3_path)


def process_audio(audio_data: np.ndarray, samplerate: int) -> None:
    if audio_data.size == 0:
        print("[SKIP] Empty audio")
        beep_error()
        return

    duration = audio_data.shape[0] / samplerate
    if duration < MIN_AUDIO_DURATION:
        print(f"[SKIP] Audio muito curto ({duration:.2f}s < {MIN_AUDIO_DURATION}s)")
        beep_error()
        return

    wav_path = write_wav(audio_data, samplerate)
    fd_mp3, mp3_path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd_mp3)
    try:
        convert_to_mp3(wav_path, mp3_path)
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass

    try:
        # Beep intermitente ascendente durante STT (Whisper)
        # 400->800 Hz, step 50, intervalo 0.7s
        with IntermittentBeep(400, 800, 50, duration=0.08, interval=0.7):
            text = transcribe_audio(mp3_path)
    except Exception as exc:
        print(f"[ERROR] Transcricao falhou: {exc}")
        beep_error()
        return
    finally:
        try:
            os.remove(mp3_path)
        except OSError:
            pass

    print("[TRANSCRIPTION]")
    print(text)

    try:
        from azure_openai import refinar_texto
        # Beep intermitente ascendente durante refinamento
        # 600->1200 Hz, step 80, intervalo 0.4s (mais agudo e mais rapido)
        with IntermittentBeep(600, 1200, 80, duration=0.06, interval=0.4):
            text = refinar_texto(text)
    except Exception as exc:
        print(f"[WARN] Refinamento falhou, usando texto cru: {exc}")

    print("[TYPING] Digitando texto...")
    try:
        type_text(text)
        print("[TYPING] Done")
    except Exception as exc:
        print(f"[ERROR] Falha ao digitar: {exc}")
        beep_error()


def normalize_key_name(name: str) -> str:
    aliases = {
        "leftctrl": "ctrl",
        "rightctrl": "ctrl",
        "leftalt": "alt",
        "rightalt": "alt",
        "leftmeta": "super",
        "rightmeta": "super",
        "leftshift": "shift",
        "rightshift": "shift",
        "win": "super",
        "windows": "super",
    }
    return aliases.get(name, name)


def key_name_from_code(code: int) -> Optional[str]:
    if code not in ecodes.KEY:
        return None
    name = ecodes.KEY[code]
    if isinstance(name, (tuple, list)):
        if not name:
            return None
        name = name[0]
    if not isinstance(name, str):
        return None
    normalized = name.replace("KEY_", "").lower()
    return normalize_key_name(normalized)


def is_combo_active(pressed_names: set, combo: set) -> bool:
    return combo.issubset(pressed_names)


ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def read_env_value(key: str) -> Optional[str]:
    if not os.path.exists(ENV_PATH):
        return None
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    return None


def write_env_value(key: str, value: str) -> None:
    lines = []
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    updated = False
    new_lines = []
    for line in lines:
        if line.startswith(f"{key}="):
            new_lines.append(f"{key}={value}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={value}")
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")
    print(f"[ENV] {key}={value} salvo em {ENV_PATH}")


def parse_proc_input_devices() -> list[Dict[str, str]]:
    devices: list[Dict[str, str]] = []
    if not os.path.exists("/proc/bus/input/devices"):
        return devices
    name = None
    handlers = None
    with open("/proc/bus/input/devices", "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("N: Name="):
                name = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("H: Handlers="):
                handlers = line.split("=", 1)[1].strip()
                if name and handlers and "kbd" in handlers.split():
                    if "ydotoold" in name.lower() or "input-emulator" in name.lower():
                        name = None
                        handlers = None
                        continue
                    event = None
                    for token in handlers.split():
                        if token.startswith("event"):
                            event = token
                            break
                    if event:
                        devices.append(
                            {
                                "name": name,
                                "event": event,
                                "path": f"/dev/input/{event}",
                            }
                        )
                name = None
                handlers = None
    return devices


def select_keyboard_device() -> Optional[str]:
    # 1. Checar variavel de ambiente
    env_var = os.environ.get("INPUT_DEVICE")
    if env_var:
        print(f"[INPUT] Usando INPUT_DEVICE (env): {env_var}")
        return env_var

    # 2. Checar .env
    saved = read_env_value("INPUT_DEVICE")
    if saved:
        print(f"[INPUT] Usando INPUT_DEVICE (.env): {saved}")
        return saved

    # 3. Perguntar pro usuario
    devices = parse_proc_input_devices()
    if not devices:
        print("[ERROR] Nenhum teclado encontrado")
        return None

    print("[INPUT] Selecione o teclado:")
    for idx, dev in enumerate(devices):
        print(f"  [{idx}] {dev['name']} -> {dev['path']}")

    while True:
        try:
            choice = input("Escolha o indice do teclado: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not choice.isdigit():
            print("[INPUT] Escolha invalida")
            continue
        index = int(choice)
        if 0 <= index < len(devices):
            path = devices[index]["path"]
            print(f"[INPUT] Teclado selecionado: {path}")
            write_env_value("INPUT_DEVICE", path)
            return path
        print("[INPUT] Indice fora da lista")


def start_hotkey_listener(device_path: Optional[str]) -> None:
    path = device_path or select_keyboard_device()
    if not path:
        raise RuntimeError("No keyboard device found")
    device = InputDevice(path)
    print(f"[INPUT] Listening on {device.path} ({device.name})")

    start_kbd()

    pressed: Dict[int, bool] = {}
    ptt_active = False
    recorder = AudioRecorder()

    try:
        for event in device.read_loop():
            if event.type != ecodes.EV_KEY:
                continue
            if event.value == 2:
                continue

            if event.value == 1:
                pressed[event.code] = True
            elif event.value == 0:
                pressed[event.code] = False

            pressed_names = {
                key_name_from_code(code)
                for code, is_down in pressed.items()
                if is_down
            }
            pressed_names.discard(None)

            if is_combo_active(pressed_names, KILL_SWITCH):
                print("[STOP] Kill switch")
                return

            combo_now = is_combo_active(pressed_names, PUSH_TO_TALK)
            if combo_now and not ptt_active:
                ptt_active = True
                recorder.start()
                recorder.wait_ready()
                beep_start()
                print("[REC] Recording... release to stop")
                continue

            if not combo_now and ptt_active:
                ptt_active = False
                audio_data = recorder.stop()
                beep_stop()
                process_audio(audio_data, recorder.samplerate)
    finally:
        stop_kbd()


def main() -> None:
    parser = argparse.ArgumentParser(description="Hotkey audio recorder + transcription")
    parser.add_argument(
        "--device",
        help="Keyboard device path (overrides INPUT_DEVICE)",
    )
    parser.add_argument(
        "--skip-check",
        action="store_true",
        help="Pula verificacao de pre-requisitos",
    )
    args = parser.parse_args()

    if not args.skip_check:
        from check import run_all_checks

        if not run_all_checks():
            print()
            print("Use --skip-check para ignorar (por sua conta e risco).")
            return
        print()

    print("[IDLE] Hold Ctrl+Alt+Shift to talk")
    print("[IDLE] Ctrl+Alt+Esc to stop")
    start_hotkey_listener(args.device)


if __name__ == "__main__":
    main()
