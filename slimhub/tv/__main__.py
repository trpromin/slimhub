import sys

if "--check" in sys.argv[1:]:          # проверка потоков без окна (и без GTK)
    from .check import main

    raise SystemExit(main([a for a in sys.argv[1:] if a != "--check"]))

from .app import main

raise SystemExit(main())
