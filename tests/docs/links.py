"""Fails if a link between Markdown files of the repository names a missing file or heading."""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def prose(path):
    return re.sub(r"^```.*?^```", "", path.read_text(), flags=re.S | re.M)


def anchors(path):
    """The ids that GitHub gives headings."""
    seen, found = {}, set()
    for title in re.findall(r"^#+ (.+)$", prose(path), re.M):
        title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title).strip().lower()
        slug = re.sub(r"[^\w\- ]", "", title).replace(" ", "-")
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        found.add(f"{slug}-{n}" if n else slug)
    return found


bad = 0
for page in [ROOT / "README.md", *ROOT.glob("docs/**/*.md"), *ROOT.glob("pkg/*/README.md"), *ROOT.glob("apps/site/*.md"), *ROOT.glob("tests/**/README.md")]:
    text = re.sub(r"`[^`\n]*`", "", prose(page))
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if re.match(r"[a-z]+:", target):
            continue
        name, _, anchor = target.partition("#")
        file = (page.parent / name).resolve() if name else page
        if not file.exists() or (anchor and file.suffix == ".md" and anchor not in anchors(file)):
            print(f"{page.relative_to(ROOT)}: {target}")
            bad += 1
sys.exit(1 if bad else 0)
