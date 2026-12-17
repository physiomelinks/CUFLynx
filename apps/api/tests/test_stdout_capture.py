"""Recording what a call prints never swaps the process's stdout (#610)."""

import io
import sys
import threading

import pytest


@pytest.fixture
def restore_stdout():
    saved = sys.stdout
    yield
    sys.stdout = saved


def test_a_capture_closed_in_another_thread_does_not_leave_stdout_closed(restore_stdout):
    """Myokit's compile capture points ``sys.stdout`` at a temporary file and
    closes it when done. A recording that starts inside that window used to
    save the file and put it back after it was closed, so every later print in
    the process failed with "I/O operation on closed file"."""
    from engine import _tee_stdout

    sys.stdout = io.StringIO()
    captured, inside, done = io.StringIO(), threading.Event(), threading.Event()

    def other_thread():
        original = sys.stdout
        sys.stdout = captured
        inside.set()
        done.wait()
        captured.close()
        sys.stdout = original

    thread = threading.Thread(target=other_thread)
    thread.start()
    inside.wait()
    with _tee_stdout():
        done.set()
        thread.join()
    print("still printing")
    assert not getattr(sys.stdout, "closed", False)


def test_each_thread_records_only_what_it_printed(restore_stdout):
    from engine import _tee_stdout

    console = io.StringIO()
    sys.stdout = console
    started, results = threading.Barrier(2), {}

    def record(name):
        with _tee_stdout() as recorded:
            started.wait()
            for _ in range(50):
                print(name)
        results[name] = recorded.getvalue()

    threads = [threading.Thread(target=record, args=(n,)) for n in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == {"a": "a\n" * 50, "b": "b\n" * 50}
    assert console.getvalue().count("a\n") == 50


def test_nested_recordings_both_keep_what_was_printed(restore_stdout):
    from engine import _tee_stdout

    sys.stdout = io.StringIO()
    with _tee_stdout() as outer:
        print("one")
        with _tee_stdout() as inner:
            print("two")
    assert (outer.getvalue(), inner.getvalue()) == ("one\ntwo\n", "two\n")
