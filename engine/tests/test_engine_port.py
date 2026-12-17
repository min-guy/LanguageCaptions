import socket

from app.main import USUAL_PORT, _bind


def test_auto_takes_the_usual_port_or_any_free_one() -> None:
    first = _bind("127.0.0.1", "auto")
    try:
        # the usual port, unless something on this computer already has it
        assert first.getsockname()[1] == USUAL_PORT or _usual_port_taken()
        second = _bind("127.0.0.1", "auto")  # usual port taken now: any other
        try:
            assert second.getsockname()[1] not in (0, USUAL_PORT)
        finally:
            second.close()
    finally:
        first.close()


def test_explicit_port_and_worker() -> None:
    s = _bind("127.0.0.1", "0")
    w = _bind("127.0.0.1", "auto", worker=True)  # a worker never takes the usual port
    try:
        assert s.getsockname()[1] != 0
        assert w.getsockname()[1] != USUAL_PORT
    finally:
        s.close()
        w.close()


def _usual_port_taken() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", USUAL_PORT), timeout=0.5):
            return True
    except OSError:
        return False
