"""Files are read in a process apart, which a file may end, but not Dossier."""

from __future__ import annotations

import io
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from dossier import apart
from dossier.apart import Apart, Stopped
from dossier.demo import sample_service, sample_setup
from dossier.readers import CannotRead

TEXT = {"type": "text"}


def read(a: Apart, content: bytes, media: str = "text/markdown"):
    return a.do("read", TEXT, content, media, [r"W-\d+"], [], [])


def fax(pages: int, side: int) -> bytes:
    out = io.BytesIO()
    ims = [Image.new("1", (side, side)) for _ in range(pages)]
    ims[0].save(out, format="TIFF", compression="group4", save_all=True, append_images=ims[1:])
    return out.getvalue()


@pytest.fixture
def small():
    a = Apart(400, 20)
    yield a
    a.stop()


def test_it_reads_and_says_what_it_can_not_read(small):
    assert read(small, b"# One\nShut W-101.\n").facts[0].names[0].text == "W-101"
    with pytest.raises(CannotRead, match="UTF-8"):
        read(small, b"\xff\xfe")
    assert read(small, b"# Two\nW-102\n").facts  # the same process goes on


def test_a_file_that_needs_too_much_memory_is_not_read_and_the_next_one_is(small):
    with pytest.raises(CannotRead, match="MB"):
        read(small, b"# x\nW-1\n" * 2_000_000)
    assert read(small, b"# One\nW-101\n").facts


def test_a_file_that_takes_too_long_is_not_read():
    a = Apart(400, 0.01)
    with pytest.raises(CannotRead, match=r"more than 0\.01 seconds"):
        read(a, b"# One\nW-101\n")
    a.stop()


def test_a_reader_that_ends_its_process_does_not_end_this_one(small):
    read(small, b"# One\nW-101\n")
    small._process.kill()
    small._process.join()
    assert read(small, b"# One\nW-101\n").facts


def test_stopping_says_nothing_about_the_file(small):
    read(small, b"# One\nW-101\n")
    small.stop()
    with pytest.raises(Stopped):
        read(small, b"# One\nW-101\n")


def test_a_fax_with_large_pages_is_shown_a_page_at_a_time():
    a = Apart(800, 30)
    png = a.do("picture", fax(8, 8000), "image/tiff", 8)  # all eight together take gigabytes
    assert max(Image.open(io.BytesIO(png)).size) == 2000
    with pytest.raises(CannotRead, match="pixels"):
        a.do("picture", fax(1, 9500), "image/tiff", 1)
    a.stop()


async def test_the_page_can_ask_for_every_picture_at_once(tmp_path):
    svc = sample_service(tmp_path)
    svc.set_up("northfield", sample_setup(), "test")
    assert (await svc.look())["read"] >= 3
    drawing = svc.store.documents(type_="drawing")[0]
    ready = threading.Barrier(8)

    def one(_: int) -> bytes:
        ready.wait()
        return svc.picture(drawing.current, 1)

    with ThreadPoolExecutor(8) as pool:
        assert all(p.startswith(b"\x89PNG") for p in pool.map(one, range(8)))
    await svc.stop()


def test_what_no_store_takes_is_left_out():
    rows = b'[{"n": 1, "a": NaN, "b": Infinity, "t": "W-101\\ud800 \\u0000x"}]'
    got = apart.read({"type": "rows", "key": ["n"], "names": []}, rows, "application/json", [r"W-\d+"], [], [])
    assert got.facts[0].data == {"n": 1, "a": None, "b": None, "t": "W-101? x"}


def test_a_table_with_very_many_rows_is_refused(monkeypatch):
    monkeypatch.setattr(apart, "MOST", 2)
    with pytest.raises(CannotRead, match="at most 2"):
        apart.read({"type": "rows"}, b"a\n1\n2\n3\n", "text/csv", ["W"], [], [])
