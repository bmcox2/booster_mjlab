"""Make the 5-slide test deck that feeds P1-P4 until the real deck exists (presentation_plan.md 9.0).

    uv run python -m speech.present.testdeck            # -> deck/test/talk.pptx + talk.pdf
    uv run python -m speech.present.testdeck --check    # also render the PDF with pdftoppm and check the page count

The real deck comes as talk.pptx (text + speaker notes) + talk.pdf (PowerPoint's or Google Slides' own export: the slide
images, D4). Here both are made in code: the .pptx with python-pptx, and a stand-in PDF drawn with Pillow from the same
text (python-pptx can't render slides). The speaker notes carry the `@` directives P1 parses (@time, @point, @optional,
@video), so the deck pipeline has something real to read.
"""

import argparse
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches, Pt

from speech.config import SPEECH_DIR

OUT_DIR = SPEECH_DIR / "deck" / "test"

# (title, bullets, speaker notes). Notes = what Talos should say, in Boston's words; lines starting with @ are
# directives for the deck pipeline (stripped before the LLM sees the notes).
SLIDES = [
    ("How I Was Made", ["Talos, a Booster K1 humanoid", "SIGRobotics, University of Illinois"],
     "Say hello and introduce yourself: name, the club, what the talk is about.\n"
     "@time 30"),
    ("My Body", ["About 95 cm tall, 22 motors", "Head 2, arms 4 each, legs 6 each", "No hands or wrists (yet)"],
     "Describe the body plainly. Joke a little about having no hands.\n"
     "@time 45\n"
     "@point yes"),
    ("Learning to Move", ["Motion capture of people talking", "Practice in simulation, with a score for copying it",
                          "Thousands of copies of me at once"],
     "The DeepMimic idea: copy recorded human motion, get a score for matching it, practice millions of times.\n"
     "Mention the lean-back bug as a funny failure.\n"
     "@time 60\n"
     "@video ../docs/media/sim_live.webp"),
    ("Choosing Gestures", ["Find real people's motion that fits my voice", "Tags for waves, points and nods"],
     "How gestures are picked while I talk: retrieval from recorded people, matched to the rhythm of my speech.\n"
     "@time 45\n"
     "@optional"),
    ("Questions?", ["Ask me anything"],
     "Thank everyone and invite questions.\n"
     "@time 15"),
]

W, H = 1920, 1080  # 16:9, the size P1 renders slides at
FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
FONT_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def make_pptx(path: Path) -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)  # 16:9
    layout = prs.slide_layouts[1]  # "Title and Content"
    for title, bullets, notes in SLIDES:
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        body.text = bullets[0]
        for line in bullets[1:]:
            body.add_paragraph().text = line
        for paragraph in body.paragraphs:
            paragraph.font.size = Pt(28)
        slide.notes_slide.notes_text_frame.text = notes
    prs.save(path)


def _font(path: Path, size: int):
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size)


def render_slide(n: int, title: str, bullets: list[str]) -> Image.Image:
    """A plain slide image: title bar, bullets, slide number (a stand-in for the PDF a real deck exports)."""
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, W, 200], fill=(19, 41, 75))  # Illinois blue
    draw.text((100, 100), title, font=_font(FONT_BOLD, 84), fill="white", anchor="lm")
    body = _font(FONT, 56)
    for i, line in enumerate(bullets):
        y = 330 + i * 120
        draw.ellipse([110, y - 12, 134, y + 12], fill=(232, 74, 39))  # Illinois orange
        draw.text((170, y), line, font=body, fill=(30, 30, 30), anchor="lm")
    draw.text((W - 60, H - 50), str(n), font=_font(FONT, 36), fill=(120, 120, 120), anchor="rm")
    return img


def make_pdf(path: Path) -> None:
    pages = [render_slide(n, title, bullets) for n, (title, bullets, _) in enumerate(SLIDES, 1)]
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=144)


def check_pdf(pdf: Path) -> None:
    """Render the PDF the way P1 will (pdftoppm) and check one PNG per slide."""
    if shutil.which("pdftoppm") is None:
        raise SystemExit("pdftoppm not found: sudo apt install poppler-utils")
    png_dir = pdf.parent / "slides_check"
    shutil.rmtree(png_dir, ignore_errors=True)
    png_dir.mkdir()
    subprocess.run(["pdftoppm", "-scale-to-x", "1920", "-scale-to-y", "-1", "-png", str(pdf), str(png_dir / "slide")],
                   check=True)
    pngs = sorted(png_dir.glob("slide-*.png"))
    sizes = {Image.open(p).size for p in pngs}
    if len(pngs) != len(SLIDES):
        raise SystemExit(f"pdftoppm made {len(pngs)} PNGs for {len(SLIDES)} slides")
    print(f"pdftoppm OK: {len(pngs)} PNGs, size {sizes} in {png_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Make deck/test/talk.pptx + talk.pdf (the presentation test deck).")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--check", action="store_true", help="render the PDF with pdftoppm and check the page count")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    make_pptx(args.out / "talk.pptx")
    make_pdf(args.out / "talk.pdf")
    print(f"wrote {args.out / 'talk.pptx'} and {args.out / 'talk.pdf'} ({len(SLIDES)} slides)")
    if args.check:
        check_pdf(args.out / "talk.pdf")


if __name__ == "__main__":
    main()
