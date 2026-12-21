"""Deck pipeline (presentation_plan.md P1): talk.pptx + talk.pdf -> deck.json + slides/NN.png + media/.

    uv run python -m speech.present.deck build deck/test            # a deck folder, or the .pptx itself
    uv run python -m speech.present.deck build deck/test --force    # rebuild even if nothing changed

The .pptx gives the titles, text and speaker notes; the PDF exported from PowerPoint / Google Slides gives the slide
images (D4; LibreOffice makes the PDF when there is none). Everything lands next to the .pptx with relative paths, so
the folder can be copied to the robot as it is. `load_deck` is what the rest of presentation mode uses: standard library
only (python-pptx is only needed to build).

Directives in the speaker notes, one per line, taken out of the notes the LLM sees:
    @time 60 (or 1:30)     seconds planned for this slide
    @point yes             Talos should point at something on this slide
    @optional              the whole slide may be skipped when the talk runs late
    @video clip.mp4        played on the slide; path from the deck folder, speech/ or the repo root

Slides hidden in PowerPoint are left out; `n` counts the slides that are shown.
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from speech.config import SPEECH_DIR

FORMAT = 1  # raise when deck.json's layout or the rendering changes: older builds are then redone
IMAGE_WIDTH = 1920
DEFAULT_BUDGET_S = 45.0  # a slide without @time (with a warning)
STALE_PDF_S = 600  # the .pptx saved this much later than the PDF: probably edited and not exported again
VIDEO_TYPES = {".mp4", ".webm", ".webp", ".gif"}  # what a browser plays
YES_NO = {"": True, "yes": True, "true": True, "no": False, "false": False}


class DeckError(Exception):
    """The deck can't be built; the message lists every problem found."""


@dataclass
class Slide:
    n: int  # 1-based, as shown
    title: str
    text: str  # everything else written on the slide
    notes: str  # speaker notes without the directives
    image: str  # relative to the deck folder, like `video`
    budget_s: float
    video: str | None = None
    point: bool = False
    optional: bool = False


@dataclass
class Deck:
    title: str
    budget_s: float  # sum over all slides, optional ones included
    slides: list[Slide]
    sources: dict[str, str]  # file -> sha256, to know when to rebuild
    format: int = FORMAT
    dir: Path = field(default=Path(), compare=False)  # where it was loaded from (not in deck.json)

    def path(self, relative: str) -> Path:
        return self.dir / relative


def load_deck(deck_dir: Path) -> Deck:
    """Read a built deck. Needs no python-pptx, so it works on the robot."""
    file = Path(deck_dir) / "deck.json"
    if not file.exists():
        raise DeckError(f"{file} not found: run `uv run python -m speech.present.deck build {deck_dir}` first")
    data = json.loads(file.read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise DeckError(f"{file} has format {data.get('format')}, this code needs {FORMAT}: build the deck again")
    data["slides"] = [Slide(**s) for s in data["slides"]]
    return Deck(**data, dir=Path(deck_dir))


# --- speaker notes ---


def parse_seconds(value: str) -> float:
    """'60', '60s' or '1:30' -> seconds."""
    match = re.fullmatch(r"(?:(\d+):([0-5]\d)|(\d+(?:\.\d+)?)\s*s?)", value.strip())
    seconds = 0.0
    if match:
        seconds = int(match[1]) * 60 + int(match[2]) if match[1] else float(match[3])
    if seconds <= 0:
        raise ValueError(f"@time needs seconds (60) or minutes (1:30), got '{value}'")
    return float(seconds)


def parse_notes(raw: str) -> tuple[str, dict, list[str]]:
    """Split speaker notes into (notes for the LLM, directives, problems)."""
    kept, found, problems = [], {}, []
    # PowerPoint: Shift+Enter is a vertical tab, and pasted text brings non-breaking spaces
    for line in raw.replace("\v", "\n").replace("\xa0", " ").splitlines():
        line = line.strip()
        if not line.startswith("@"):
            kept.append(line)
            continue
        name, _, value = line[1:].partition(" ")
        name, value = name.lower(), value.strip()
        try:
            if name in found:
                raise ValueError(f"@{name} is there twice")
            if name == "time":
                found[name] = parse_seconds(value)
            elif name in ("point", "optional"):
                if value.lower() not in YES_NO:
                    raise ValueError(f"@{name} takes yes or no, got '{value}'")
                found[name] = YES_NO[value.lower()]
            elif name == "video":
                if not value:
                    raise ValueError("@video needs a file")
                found[name] = value
            else:
                raise ValueError(f"unknown directive '{line}' (known: @time, @point, @optional, @video)")
        except ValueError as e:
            problems.append(str(e))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip(), found, problems


# --- the .pptx ---


def _shape_texts(shapes, skip_id: int | None) -> list[str]:
    """Text of the shapes in order, inside groups and tables too; not the title, slide number, date or footer."""
    from pptx.enum.shapes import PP_PLACEHOLDER as PH

    out = []
    for shape in shapes:
        if shape.shape_id == skip_id:
            continue
        if shape.is_placeholder and shape.placeholder_format.type in (PH.SLIDE_NUMBER, PH.DATE, PH.FOOTER):
            continue
        if hasattr(shape, "shapes"):  # a group
            out += _shape_texts(shape.shapes, skip_id)
        elif getattr(shape, "has_table", False) and shape.has_table:
            out += [" | ".join(cell.text.strip() for cell in row.cells) for row in shape.table.rows]
        elif shape.has_text_frame:
            out.append(shape.text_frame.text)
    return [t for t in (text.replace("\v", "\n").strip() for text in out) if t]


def read_pptx(path: Path) -> list[dict]:
    """Every slide in the file: title, text, raw notes, hidden."""
    from pptx import Presentation

    slides = []
    for slide in Presentation(str(path)).slides:
        title = slide.shapes.title
        slides.append({
            "title": " ".join(title.text_frame.text.split()) if title is not None else "",
            "text": "\n".join(_shape_texts(slide.shapes, title.shape_id if title is not None else None)),
            "notes": (slide.notes_slide.notes_text_frame.text
                      if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None else ""),
            "hidden": slide._element.get("show") in ("0", "false"),
        })
    return slides


# --- the PDF ---


def _run(cmd: list[str], hint: str) -> None:
    if shutil.which(cmd[0]) is None:
        raise DeckError(f"{cmd[0]} not found: {hint}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode:
        raise DeckError(f"{cmd[0]} failed: {(result.stderr or result.stdout).strip()}")


def convert_to_pdf(pptx: Path, out_dir: Path) -> Path:
    """The fallback without an exported PDF: LibreOffice (fonts and layout may differ from PowerPoint's)."""
    _run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx)],
         f"export the slides as {pptx.with_suffix('.pdf').name} next to {pptx.name} (best), "
         "or install LibreOffice: sudo apt install libreoffice-impress")
    pdf = out_dir / f"{pptx.stem}.pdf"
    if not pdf.exists():
        raise DeckError(f"LibreOffice made no PDF from {pptx}")
    return pdf


def render_pdf(pdf: Path, out_dir: Path) -> list[Path]:
    """One PNG per page, in page order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _run(["pdftoppm", "-scale-to-x", str(IMAGE_WIDTH), "-scale-to-y", "-1", "-png", str(pdf), str(out_dir / "page")],
         "sudo apt install poppler-utils")
    return sorted(out_dir.glob("page-*.png"), key=lambda p: int(p.stem.rpartition("-")[2]))


# --- build ---


def sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def find_video(value: str, deck_dir: Path) -> Path | None:
    for base in (deck_dir, SPEECH_DIR, SPEECH_DIR.parent):
        if (base / value).is_file():
            return (base / value).resolve()
    return None


def find_pptx(target: Path) -> Path:
    """The .pptx itself, or the one in a deck folder."""
    if target.is_dir():
        found = [p for p in sorted(target.glob("*.pptx")) if not p.name.startswith("~$")]  # ~$ = open in PowerPoint
        if len(found) != 1:
            raise DeckError(f"{target} has {len(found)} .pptx files, expected one: give the file itself")
        return found[0]
    if target.suffix.lower() != ".pptx" or not target.is_file():
        raise DeckError(f"no .pptx at {target}")
    return target


def is_current(deck_dir: Path, sources: dict[str, str]) -> Deck | None:
    """The deck already built from exactly these files, if it's complete."""
    try:
        deck = load_deck(deck_dir)
    except (DeckError, ValueError, TypeError, KeyError):
        return None
    files = [f for s in deck.slides for f in (s.image, s.video) if f]
    return deck if deck.sources == sources and all(deck.path(f).is_file() for f in files) else None


def build(target: Path, force: bool = False) -> tuple[Deck, list[str], bool]:
    """Build the deck -> (deck, warnings, rebuilt). Nothing on disk changes unless the whole build works."""
    pptx = find_pptx(Path(target))
    deck_dir, pdf = pptx.parent, pptx.with_suffix(".pdf")
    problems, warnings = [], []

    every = read_pptx(pptx)
    shown = [i for i, s in enumerate(every) if not s["hidden"]]
    if not shown:
        raise DeckError(f"{pptx} has no slides to show")
    slides, videos = [], {}
    for n, i in enumerate(shown, 1):
        raw = every[i]
        notes, found, bad = parse_notes(raw["notes"])
        problems += [f"slide {n}: {p}" for p in bad]
        if not raw["title"]:
            warnings.append(f"slide {n}: no title")
        if not notes:
            warnings.append(f"slide {n}: no speaker notes, so the script writer only has the slide itself")
        if "time" not in found and not any("@time" in p for p in bad):
            warnings.append(f"slide {n}: no @time, using {DEFAULT_BUDGET_S:.0f} s")
        video = None
        if "video" in found:
            source = find_video(found["video"], deck_dir)
            if source is None:
                problems.append(f"slide {n}: video not found: {found['video']}")
            elif source.suffix.lower() not in VIDEO_TYPES:
                problems.append(f"slide {n}: browsers can't play {source.name}, convert it to .mp4 (H.264)")
            else:
                video = f"media/{n:02d}_{re.sub(r'[^A-Za-z0-9._-]+', '_', source.name)}"
                videos[video] = source
        slides.append(Slide(n=n, title=raw["title"], text=raw["text"], notes=notes, image=f"slides/{n:02d}.png",
                            budget_s=found.get("time", DEFAULT_BUDGET_S), video=video,
                            point=found.get("point", False), optional=found.get("optional", False)))

    has_pdf = pdf.is_file()
    if not has_pdf:
        warnings.append(f"no {pdf.name}: slides drawn by LibreOffice, fonts and layout may differ from yours")
    elif pptx.stat().st_mtime - pdf.stat().st_mtime > STALE_PDF_S:
        warnings.append(f"{pdf.name} is older than {pptx.name}: export it again if the slides themselves changed")
    if problems:
        raise DeckError("\n".join(problems))

    sources = {pptx.name: sha256(pptx)} | ({pdf.name: sha256(pdf)} if has_pdf else {})
    sources |= {name: sha256(source) for name, source in videos.items()}
    if not force and (deck := is_current(deck_dir, sources)):
        return deck, warnings, False

    with tempfile.TemporaryDirectory(dir=deck_dir, prefix=".build_") as tmp:  # same disk: the renames are instant
        tmp = Path(tmp)
        pages = render_pdf(pdf if has_pdf else convert_to_pdf(pptx, tmp), tmp / "pages")
        # PDF exports leave hidden slides out or keep them, depending on the program and its settings
        if len(pages) == len(every):
            pages = [pages[i] for i in shown]
        elif len(pages) != len(shown):
            hidden = f" ({len(every) - len(shown)} more hidden)" if len(every) != len(shown) else ""
            raise DeckError(f"{pdf.name} has {len(pages)} pages but {pptx.name} has {len(shown)} slides{hidden}: "
                            "export the PDF again, one slide per page")
        for name in ("slides", "media"):
            (tmp / name).mkdir()
        for slide, page in zip(slides, pages, strict=True):
            page.rename(tmp / slide.image)
        for name, source in videos.items():
            shutil.copyfile(source, tmp / name)

        deck = Deck(title=slides[0].title or pptx.stem, budget_s=sum(s.budget_s for s in slides), slides=slides,
                    sources=sources, dir=deck_dir)
        data = asdict(deck)
        del data["dir"]
        (tmp / "deck.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        (deck_dir / "deck.json").unlink(missing_ok=True)  # an interrupted swap then reads as "not built"
        for name in ("slides", "media"):
            shutil.rmtree(deck_dir / name, ignore_errors=True)
            if any((tmp / name).iterdir()):
                (tmp / name).rename(deck_dir / name)
        (tmp / "deck.json").rename(deck_dir / "deck.json")
    return deck, warnings, True


def clock(seconds: float) -> str:
    return f"{int(round(seconds)) // 60}:{int(round(seconds)) % 60:02d}"


def summary(deck: Deck) -> str:
    lines = [f"{deck.title}: {len(deck.slides)} slides, {clock(deck.budget_s)} planned"]
    if optional := sum(s.budget_s for s in deck.slides if s.optional):
        lines[0] += f" ({clock(deck.budget_s - optional)} without the optional slides)"
    for s in deck.slides:
        marks = [m for m, on in (("point", s.point), ("optional", s.optional), (f"video {s.video}", s.video)) if on]
        lines.append(f"  {s.n:2d}  {clock(s.budget_s):>5}  {s.title or '(no title)'}"
                     + (f"  [{', '.join(marks)}]" if marks else ""))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Turn talk.pptx + talk.pdf into deck.json + slide images.")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("build", help="build the deck (skipped when the files haven't changed)")
    cmd.add_argument("deck", type=Path, help="deck folder, or the .pptx in it")
    cmd.add_argument("--force", action="store_true", help="rebuild even if nothing changed")
    args = parser.parse_args()
    start = time.monotonic()
    try:
        deck, warnings, rebuilt = build(args.deck, args.force)
    except DeckError as e:
        raise SystemExit(f"deck not built:\n{e}") from None
    print(summary(deck))
    for warning in warnings:
        print(f"warning: {warning}")
    print(f"{'built' if rebuilt else 'already up to date:'} {deck.dir / 'deck.json'} ({time.monotonic() - start:.1f} s)")


if __name__ == "__main__":
    main()
