import sys
import time
import traceback
from store import Library


def run(library, mid, source=None):
    with library.processing_lock(mid) as acquired:
        if not acquired:
            return 2
        return _process(library, mid, source)


def _process(library, mid, source):
    last_time = 0
    def update(message):
        nonlocal last_time
        if time.monotonic() - last_time > 0.8:
            library.status(mid, "processando", message)
            last_time = time.monotonic()
    try:
        library.initialize()
        library.prepare_processing(mid)
        library.status(mid, "processando", "Carregando modelos locais…")
        from engine import import_track, process
        folder = library.folder(mid)
        if source:
            update("Importando faixa de áudio…")
            import_track(source, folder)
        rows, duration = process(folder, library.meeting(mid)["lang"], update, library.call_context(mid))
        library.save(mid, rows, duration)
    except Exception as exc:
        traceback.print_exc()
        library.status(mid, "erro", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run(Library(), *sys.argv[1:]))
