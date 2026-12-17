import threading
import time

from app.media import ytdlp_lock


def test_upgrade_waits_for_downloads_and_new_downloads_wait_for_it() -> None:
    events: list[str] = []
    started = threading.Event()

    def download(name: str, hold: float) -> None:
        with ytdlp_lock.using():
            events.append(f"{name} start")
            started.set()
            time.sleep(hold)
            events.append(f"{name} end")

    def upgrade() -> None:
        with ytdlp_lock.updating():
            events.append("upgrade")
            time.sleep(0.05)

    a = threading.Thread(target=download, args=("a", 0.2))
    a.start()
    started.wait()
    u = threading.Thread(target=upgrade)
    u.start()
    time.sleep(0.05)
    b = threading.Thread(target=download, args=("b", 0))
    b.start()
    for t in (a, u, b):
        t.join(5)
    assert events == ["a start", "a end", "upgrade", "b start", "b end"]
