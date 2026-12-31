"""slimhub-outputs — выходы изображения и звука из командной строки (SSH, Cockpit).

  slimhub-outputs status     — выходы, где картинка и где звук
  slimhub-outputs reset      — сброс: картинка на первом выходе, звук по умолчанию (защита от потери картинки)
  slimhub-outputs picture HDMI-A-1 [HDMI-A-2 …] — выходы с картинкой
  slimhub-outputs audio <id> — звук на выход (id из status)
  slimhub-outputs apply      — применить сохранённое (делает лаунчер при старте и при подключении выхода)
  slimhub-outputs idle-off | idle-on — для swayidle: погасить и включить экран
  slimhub-outputs picker     — окно выбора звука (долгое «Меню»)
  slimhub-outputs osd        — плашка громкости (её держит лаунчер, команды — строки JSON на stdin)
"""
from __future__ import annotations

import json
import logging
import sys

from slimhub import outputs


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    cmd = argv[0] if argv else "status"
    if cmd == "picker":
        from slimhub.outputs import picker
        return picker.main()
    if cmd == "osd":
        from slimhub.outputs import osd
        return osd.main()
    if cmd == "idle-off":
        outputs.idle_off()
        return 0
    if cmd == "idle-on":
        outputs.idle_on_wake()
        return 0
    if cmd == "status":
        snap = outputs.snapshot()
        if not snap["sway"]:
            print("sway недоступен (нет SWAYSOCK): запускайте из сессии sway или с SWAYSOCK=/run/user/<uid>/sway-ipc.*.sock")
        for r in snap["rows"]:
            pic = "—" if r["picture"] is None else ("картинка" if r["picture"] else "чёрный экран")
            snd = "не подключён" if r.get("absent") else "ЗВУК" if r["audio"] else ("звук можно" if r["audioOk"] else "без звука")
            print(f"{r['id']:<48} {r['label']:<36} {pic:<14} {snd}")
        return 0
    if cmd == "reset":
        res = outputs.reset()
    elif cmd == "apply":
        res = outputs.apply()
    elif cmd == "picture" and len(argv) > 1:
        res = outputs.set_picture(argv[1:])
    elif cmd == "audio" and len(argv) == 2:
        res = outputs.set_audio(argv[1])
    else:
        print(__doc__.strip())
        return 2
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
