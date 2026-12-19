"""Pictures for the newsletter mails (2026-12-19): a green hill with the Tany Blog character hopping (GIF)
and a small leaf rule. Drawn as SVG here, rendered by headless Chrome, joined by ffmpeg.
Output: desk/data/tany/site/public/campus/mail/ (served as https://tany.im/campus/mail/...). Run: python3 desk/campus_art/make.py
Mail apps don't run scripts or SVG, so the motion is a GIF."""
import os, re, subprocess, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
AVATAR = os.path.join(ROOT, "data", "blog", "assets", "avatar.svg")
OUT = os.path.join(ROOT, "data", "tany", "site", "public", "campus", "mail")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FFMPEG = os.path.join(ROOT, "omnivoice", "engine", "gsv", "bin", "ffmpeg")


def character():
    return re.search(r"<svg[^>]*>(.*)</svg>", open(AVATAR, encoding="utf-8").read(), re.S).group(1)


def scene(hop, plane_x):
    c = character()
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 200" width="1200" height="400" style="display:block">
<rect width="600" height="200" fill="#EEF1E4"/>
<circle cx="120" cy="70" r="26" fill="#F2DC97"/>
<g stroke="#5E5A52" stroke-width="1.6" fill="none" stroke-linecap="round"><path d="M250 50 q6 -6 12 0 q6 -6 12 0"/><path d="M290 36 q5 -5 10 0 q5 -5 10 0"/></g>
<path d="M0 130 C90 95 170 105 250 125 S420 150 600 110 V200 H0z" fill="#C5D6B4"/>
<g fill="#4F7A55"><path d="M60 150 l10 -34 l10 34z"/><path d="M84 146 l8 -26 l8 26z"/><path d="M520 140 l11 -38 l11 38z"/><path d="M546 146 l8 -26 l8 26z"/></g>
<path d="M0 160 C120 130 220 140 330 158 S500 175 600 150 V200 H0z" fill="#93B387"/>
<g transform="translate(404 {78 - hop}) scale(0.86)">{c}</g>
<path d="M0 182 C140 168 260 174 380 184 S520 194 600 180 V200 H0z" fill="#5E8A61"/>
<g transform="translate({plane_x} {96 - plane_x * 0.08}) rotate(-12)"><path d="M0 10 L44 0 L18 16z" fill="#fff" stroke="#5E5A52" stroke-width="1.4"/><path d="M18 16 L44 0 L24 24z" fill="#E8735A" stroke="#5E5A52" stroke-width="1.4"/></g>
</svg>'''


def shoot(svg, path, w=1200, h=400):
    with tempfile.TemporaryDirectory() as t:
        page = os.path.join(t, "p.html")
        open(page, "w", encoding="utf-8").write(f'<html><body style="margin:0">{svg}</body></html>')
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={t}/c",
                        f"--window-size={w},{h}", f"--screenshot={path}", "file://" + page],
                       check=True, capture_output=True, timeout=60)


def main():
    os.makedirs(OUT, exist_ok=True)
    hops = [0, 5, 9, 11, 9, 5, 0, 0, 0, 0, 0, 0]
    with tempfile.TemporaryDirectory() as t:
        for i, hop in enumerate(hops):
            shoot(scene(hop, 150 + i * 6), os.path.join(t, f"f{i:02d}.png"))
        shoot(scene(0, 150), os.path.join(OUT, "hills.png"))  # still picture for apps that show only the first frame
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-framerate", "8", "-i", os.path.join(t, "f%02d.png"),
                        "-vf", "scale=600:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=48[p];[b][p]paletteuse=dither=none",
                        "-loop", "0", os.path.join(OUT, "hills.gif")], check=True)
    print(OUT, sorted(os.listdir(OUT)))


if __name__ == "__main__":
    main()
