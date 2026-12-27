"""Процесс распознавания: sherpa-onnx + модель Parakeet TDT v3. Запускается Python из окружения компонентов
(update.py), поэтому slimhub не импортирует.

    python worker.py <папка модели> [потоков]

Обмен — строками JSON. Первая строка ответа: {"ready": true, "ms": …} или {"error": …}.
Запрос: {"id", "pcm": base64 s16le 16 кГц моно, "hotwords": ["слово :3.0", …]} → {"id", "text", "ms"}.
"""
import base64
import glob
import json
import os
import sys
import tempfile
import time

RATE = 16000


def pick(folder, name):
    """Файл части модели: 8-битный вариант, если он есть."""
    files = sorted(glob.glob(os.path.join(folder, name + "*.onnx")))
    if not files:
        raise FileNotFoundError(name)
    return next((f for f in files if "int8" in f), files[0])


def threads_default() -> int:
    """Одно ядро всегда остаётся интерфейсу: на 4 ядрах (i3-9100) распознавание в 4 потока на секунды забирало весь
    процессор, и окна WebKit «замерзали»."""
    return max(1, min(4, (os.cpu_count() or 2) - 1))


class Recognizer:
    def __init__(self, folder, threads):
        import sherpa_onnx
        base = dict(encoder=pick(folder, "encoder"), decoder=pick(folder, "decoder"), joiner=pick(folder, "joiner"),
                    tokens=os.path.join(folder, "tokens.txt"), num_threads=threads, model_type="nemo_transducer")
        self.hot = False
        vocab = os.path.join(folder, "bpe.vocab")
        if os.path.isfile(vocab):       # подсказки слов: нужен словарь BPE и поиск по лучу
            try:
                fd, seed = tempfile.mkstemp(suffix=".txt")      # непустой список включает разбор подсказок в запросах
                os.write(fd, b"slimhub\n")
                os.close(fd)
                try:
                    self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(
                        decoding_method="modified_beam_search", max_active_paths=4, hotwords_file=seed,
                        hotwords_score=1.5, modeling_unit="bpe", bpe_vocab=vocab, **base)
                finally:
                    os.unlink(seed)
                self.hot = True
                return
            except Exception as e:  # noqa: BLE001 — другая версия библиотеки: работаем без подсказок
                print("hotwords:", e, file=sys.stderr)
        self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(**base)

    def text(self, samples, hotwords=None):
        s = self.rec.create_stream(hotwords="/".join(hotwords)) if self.hot and hotwords else self.rec.create_stream()
        s.accept_waveform(RATE, samples)
        self.rec.decode_stream(s)
        return s.result.text.strip()


def main():
    # stdout занят ответами: всё, что печатает библиотека, уходит в stderr
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    def send(d):
        out.write(json.dumps(d, ensure_ascii=False) + "\n")
        out.flush()

    t0 = time.monotonic()
    try:
        import numpy as np
        rec = Recognizer(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else threads_default())
    except Exception as e:  # noqa: BLE001
        send({"error": f"{type(e).__name__}: {e}"[:300]})
        return 1
    send({"ready": True, "hotwords": rec.hot, "ms": round((time.monotonic() - t0) * 1000)})
    for line in sys.stdin:
        try:
            q = json.loads(line)
        except ValueError:
            continue
        t0 = time.monotonic()
        try:
            pcm = np.frombuffer(base64.b64decode(q["pcm"]), dtype="<i2").astype("float32") / 32768
            hot = q.get("hotwords") or []
            try:
                text = rec.text(pcm, hot)
            except Exception:  # noqa: BLE001 — неподходящая подсказка не должна мешать распознаванию
                if not hot:
                    raise
                text = rec.text(pcm)
            send({"id": q.get("id"), "text": text, "ms": round((time.monotonic() - t0) * 1000)})
        except Exception as e:  # noqa: BLE001
            send({"id": q.get("id"), "error": f"{type(e).__name__}: {e}"[:300]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
