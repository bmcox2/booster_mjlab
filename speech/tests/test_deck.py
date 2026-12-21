"""speech/src/speech/present/deck.py (presentation_plan.md P1): .pptx + PDF -> deck.json + slide images + videos."""

import json
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from speech.present import deck as d

needs_poppler = pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="pdftoppm (poppler-utils) not installed")
COLORS = ["red", "lime", "blue", "yellow"]  # page n's colour, to check which page became which slide

SLIDES = [
    ("Hello", "Talos", "Say hello.\n@time 30"),
    ("Body", "22 motors", "Describe the body.\n@time 1:30\n@point yes\nNo hands yet."),
    ("Moving", "Practice", "Lean-back bug.\n@video clip one.webp\n@optional\n@time 60"),
]


def make_deck(folder, slides=SLIDES, pages=None, hidden=()):
    folder.mkdir(exist_ok=True)
    prs = Presentation()
    for i, (title, body, notes) in enumerate(slides):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text, slide.placeholders[1].text = title, body
        if notes is not None:
            slide.notes_slide.notes_text_frame.text = notes
        if i in hidden:
            slide._element.set("show", "0")
    prs.save(folder / "talk.pptx")
    make_pdf(folder / "talk.pdf", range(len(slides)) if pages is None else pages)
    Image.new("RGB", (8, 8)).save(folder / "clip one.webp")
    return folder


def make_pdf(path, pages):
    images = [Image.new("RGB", (320, 180), COLORS[i]) for i in pages]
    images[0].save(path, save_all=True, append_images=images[1:])


def page_of(deck, slide):
    """Which PDF page a slide's image came from."""
    with Image.open(deck.path(slide.image)) as img:
        assert img.width == d.IMAGE_WIDTH
        r, g, b = img.convert("RGB").getpixel((img.width // 2, img.height // 2))
    return {(1, 0, 0): 0, (0, 1, 0): 1, (0, 0, 1): 2, (1, 1, 0): 3}[(r > 128, g > 128, b > 128)]


# --- notes ---


def test_parse_notes():
    notes, found, problems = d.parse_notes("First.\n@time 60\n  @Point\n\nMail me@x.org.\n@optional no\n@video a b.mp4")
    assert notes == "First.\n\nMail me@x.org."
    assert found == {"time": 60.0, "point": True, "optional": False, "video": "a b.mp4"} and not problems


def test_parse_notes_powerpoint_characters():
    assert d.parse_notes("Hi.\v@time\xa045\vBye.") == ("Hi.\nBye.", {"time": 45.0}, [])


@pytest.mark.parametrize("line", ["@tiem 60", "@time", "@time soon", "@time 0", "@time 1:75", "@point left", "@video",
                                  "@time 5\n@time 6"])
def test_parse_notes_reports_mistakes(line):
    assert len(d.parse_notes(line)[2]) == 1


@pytest.mark.parametrize("value, seconds", [("60", 60), ("60s", 60), ("7.5 s", 7.5), ("1:30", 90), ("0:45", 45)])
def test_parse_seconds(value, seconds):
    assert d.parse_seconds(value) == seconds


# --- build ---


@needs_poppler
def test_build(tmp_path):
    folder = make_deck(tmp_path / "talk")
    deck, warnings, rebuilt = d.build(folder)
    assert rebuilt and not warnings
    data = json.loads((folder / "deck.json").read_text())
    assert set(data["sources"]) == {"talk.pptx", "talk.pdf", "media/03_clip_one.webp"}
    del data["sources"]
    assert data == {
        "title": "Hello", "budget_s": 180.0, "format": d.FORMAT,
        "slides": [
            {"n": 1, "title": "Hello", "text": "Talos", "notes": "Say hello.", "image": "slides/01.png",
             "budget_s": 30.0, "video": None, "point": False, "optional": False},
            {"n": 2, "title": "Body", "text": "22 motors", "notes": "Describe the body.\nNo hands yet.",
             "image": "slides/02.png", "budget_s": 90.0, "video": None, "point": True, "optional": False},
            {"n": 3, "title": "Moving", "text": "Practice", "notes": "Lean-back bug.", "image": "slides/03.png",
             "budget_s": 60.0, "video": "media/03_clip_one.webp", "point": False, "optional": True},
        ],
    }
    assert [page_of(deck, s) for s in deck.slides] == [0, 1, 2]
    assert d.load_deck(folder) == deck
    assert not list(folder.glob(".build_*"))


@needs_poppler
def test_built_folder_can_be_moved(tmp_path):
    d.build(make_deck(tmp_path / "talk"))
    deck = d.load_deck(shutil.move(tmp_path / "talk", tmp_path / "robot"))
    assert all(deck.path(f).is_file() for s in deck.slides for f in (s.image, s.video) if f)


@needs_poppler
def test_rebuilds_only_on_change(tmp_path):
    folder = make_deck(tmp_path / "talk")
    d.build(folder)
    assert not d.build(folder / "talk.pptx")[2]
    assert d.build(folder, force=True)[2]
    (folder / "slides" / "02.png").unlink()
    assert d.build(folder)[2]
    Image.new("RGB", (9, 9)).save(folder / "clip one.webp")
    assert d.build(folder)[2]
    make_deck(folder, SLIDES[:2])  # one slide less: its image and video go too
    assert d.build(folder)[2]
    assert [p.name for p in sorted((folder / "slides").iterdir())] == ["01.png", "02.png"]
    assert not (folder / "media").exists()


@needs_poppler
def test_ten_or_more_pages_stay_in_order(tmp_path):
    make_pdf(tmp_path / "a.pdf", [0] * 9 + [1, 2])
    assert [p.stem[-2:] for p in d.render_pdf(tmp_path / "a.pdf", tmp_path / "out")] == [f"{i:02d}" for i in range(1, 12)]


@needs_poppler
@pytest.mark.parametrize("pages", [[0, 2], [0, 1, 2]])  # the PDF export left the hidden slide out / kept it
def test_hidden_slide(tmp_path, pages):
    deck, _, _ = d.build(make_deck(tmp_path / "talk", pages=pages, hidden={1}))
    assert [(s.n, s.title, page_of(deck, s)) for s in deck.slides] == [(1, "Hello", 0), (2, "Moving", 2)]


@needs_poppler
def test_page_count_mismatch_keeps_the_old_build(tmp_path):
    folder = make_deck(tmp_path / "talk")
    old, _, _ = d.build(folder)
    make_pdf(folder / "talk.pdf", [0, 1])
    with pytest.raises(d.DeckError, match="2 pages but talk.pptx has 3 slides"):
        d.build(folder)
    assert d.load_deck(folder) == old and old.path("slides/03.png").is_file()


def test_all_mistakes_reported_at_once(tmp_path):
    folder = make_deck(tmp_path / "talk", [("A", "a", "x\n@tiem 5"), ("B", "b", "y\n@video gone.mp4"),
                                           ("C", "c", "z\n@video talk.pdf")])
    with pytest.raises(d.DeckError) as e:
        d.build(folder)
    assert [line[:8] for line in str(e.value).splitlines()] == ["slide 1:", "slide 2:", "slide 3:"]
    assert not (folder / "deck.json").exists()


@needs_poppler
def test_warnings(tmp_path):
    folder = make_deck(tmp_path / "talk", [("", "a", None), ("B", "b", "Notes.\n@time 20")])
    os.utime(folder / "talk.pdf", (1, 1))
    deck, warnings, _ = d.build(folder)
    assert [next(k for k in ("no title", "no speaker notes", "no @time", "older") if k in w) for w in warnings] \
        == ["no title", "no speaker notes", "no @time", "older"]
    assert deck.budget_s == d.DEFAULT_BUDGET_S + 20 and deck.title == "talk"


@needs_poppler
def test_without_pdf(tmp_path, monkeypatch):
    folder = make_deck(tmp_path / "talk")
    (folder / "talk.pdf").unlink()
    monkeypatch.setattr(d.shutil, "which", lambda cmd: None)
    with pytest.raises(d.DeckError, match="libreoffice-impress"):
        d.build(folder)
    monkeypatch.undo()

    def fake_convert(pptx, out_dir):
        make_pdf(out_dir / "talk.pdf", [0, 1, 2])
        return out_dir / "talk.pdf"

    monkeypatch.setattr(d, "convert_to_pdf", fake_convert)
    deck, warnings, _ = d.build(folder)
    assert len(deck.slides) == 3 and "LibreOffice" in warnings[0]
    assert not d.build(folder)[2]


def test_slide_text_from_groups_and_tables(tmp_path):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # title only
    slide.shapes.title.text = "T"
    box = (Inches(1), Inches(1), Inches(2), Inches(1))
    slide.shapes.add_group_shape().shapes.add_textbox(*box).text_frame.text = "in a group"
    table = slide.shapes.add_table(1, 2, *box).table
    table.cell(0, 0).text, table.cell(0, 1).text = "a", "b"
    prs.save(tmp_path / "t.pptx")
    assert d.read_pptx(tmp_path / "t.pptx")[0]["text"] == "in a group\na | b"


def test_find_pptx(tmp_path):
    with pytest.raises(d.DeckError, match="0 .pptx"):
        d.find_pptx(tmp_path)
    for name in ("talk.pptx", "~$talk.pptx"):  # the second is PowerPoint's lock file
        (tmp_path / name).touch()
    assert d.find_pptx(tmp_path) == tmp_path / "talk.pptx"


def test_loading_needs_no_pptx():
    """The robot skips the present-build group."""
    code = "import sys; sys.modules['pptx'] = None; import speech.present.deck"
    subprocess.run([sys.executable, "-c", code], check=True)
