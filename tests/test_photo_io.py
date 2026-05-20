from datetime import datetime

import pytest

from foto_recog.tools.photo_io import (
    copy_to_humanactivity,
    list_photos,
    relpath,
    save_photo,
    target_path,
    write_sidecar,
)
from foto_recog.tools.subject_parser import ParsedSubject


@pytest.fixture
def parsed() -> ParsedSubject:
    return ParsedSubject(
        captured_at=datetime(2026, 5, 11, 12, 48, 13),
        camera_id="F3 S378",
    )


def test_target_path_layout(tmp_path, parsed):
    base = tmp_path / "fotopasca"
    p = target_path(base, parsed, "IMG_0001.JPG")
    assert p == base / "20260511" / "124813_f3-s378_IMG_0001.JPG"


def test_target_path_sanitises_unsafe_chars(tmp_path, parsed):
    base = tmp_path / "fotopasca"
    p = target_path(base, parsed, "../weird name (1).jpg")
    assert ".." not in p.name
    assert " " not in p.name
    assert p.name.endswith(".jpg") or p.name.endswith("_1_.jpg")  # underscore sanitation


def test_save_photo_writes_bytes(tmp_path, parsed):
    base = tmp_path / "fotopasca"
    out = save_photo(base, parsed, "a.jpg", b"hello")
    assert out.read_bytes() == b"hello"
    assert out.parent.name == "20260511"


def test_save_photo_identical_is_idempotent(tmp_path, parsed):
    base = tmp_path / "fotopasca"
    a = save_photo(base, parsed, "a.jpg", b"hello")
    b = save_photo(base, parsed, "a.jpg", b"hello")
    assert a == b
    assert list(a.parent.iterdir()) == [a]


def test_save_photo_collision_with_different_bytes_creates_new_file(tmp_path, parsed):
    base = tmp_path / "fotopasca"
    a = save_photo(base, parsed, "a.jpg", b"first")
    b = save_photo(base, parsed, "a.jpg", b"second")
    assert a != b
    assert a.read_bytes() == b"first"
    assert b.read_bytes() == b"second"


def test_list_photos_sorted(tmp_path, parsed):
    base = tmp_path / "fotopasca"
    save_photo(base, parsed, "z.jpg", b"1")
    save_photo(base, parsed, "a.jpg", b"2")
    other = ParsedSubject(captured_at=datetime(2026, 5, 10, 1, 0, 0), camera_id="F1 S1")
    save_photo(base, other, "m.jpg", b"3")
    out = list_photos(base)
    rels = [relpath(base, p) for p in out]
    assert rels == sorted(rels)
    # earlier day comes first
    assert rels[0].startswith("20260510/")


def test_list_photos_filters_extensions(tmp_path):
    base = tmp_path / "fotopasca" / "20260511"
    base.mkdir(parents=True)
    (base / "good.jpg").write_bytes(b"x")
    (base / "good.PNG").write_bytes(b"x")
    (base / "ignore.txt").write_bytes(b"x")
    out = list_photos(tmp_path / "fotopasca")
    assert {p.name for p in out} == {"good.jpg", "good.PNG"}


def test_copy_to_humanactivity_preserves_day_bucket(tmp_path, parsed):
    foto = tmp_path / "fotopasca"
    ha = tmp_path / "humanactivity"
    src = save_photo(foto, parsed, "a.jpg", b"hello")
    dest = copy_to_humanactivity(src, foto, ha)
    assert dest.parent.name == "20260511"
    assert dest.read_bytes() == b"hello"


def test_write_sidecar(tmp_path, parsed):
    foto = tmp_path / "fotopasca"
    src = save_photo(foto, parsed, "a.jpg", b"hello")
    side = write_sidecar(src, {"human": True, "confidence": 0.9})
    assert side.exists()
    assert side.name == src.name + ".json"
