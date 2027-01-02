#!/usr/bin/env python3
"""The code of a paper for its reviewers, without names: paper/everything-emits-code.zip, paper2/what-the-walls-know-code.zip.

    python3 paper/make_code_archive.py                    # Everything Emits
    python3 paper/make_code_archive.py paper2             # What the Walls Know
    python3 paper/make_code_archive.py --also WORD ...    # more words that must not appear

Committed files only: the renderer, the experiments and the numbers behind the paper, with its CODE.md as the README. No
file and no file name may contain the author, the institution (from main.tex), the git account, the name of the repository,
or a path of the machine that a study ran on. The script stops if one does.

Left out: the interactive front-end, other projects in this repository, LICENSE, which has names, and the hashes of
commits, because a search for one finds the repository.
"""
import argparse
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# for each paper: the name of the archive, its own scripts, those of the experiments, and what to leave out
PAPERS = {
    "paper": ("everything-emits-code", "make_figures check_claims",
              """bias_check capture_rooms capture_views common field_study insertion_study light_directions material_study near_study noise_images overlap_study own_room
                 plot_convergence point_check real_rooms train_gaussians trained_rooms""", r"|test_light_bounds\.py"),
    "paper2": ("what-the-walls-know-code", "make_figures check_claims make_supplement make_viewer",
               """capture_planning capture_rooms capture_views chrome_balls common insertion_study learned_light light_aware light_bounds light_pictures light_report overlap_study own_light
                  own_room plot_convergence real_cost real_light real_plan real_rooms train_gaussians trained_rooms""", "")}
PATTERNS = ["CMakeLists.txt", "environment-gpu.yml", "src/*", "tests/*", "tools/*.cpp", "benchmarks/splat_cpu.cpp", "benchmarks/marker_sheet.json",
            "benchmarks/scenes/cornell_box.xml", "benchmarks/scenes/veach_mis.xml"]  # the last two are for the tests
WITHOUT = r"src/gui/|src/3rdParty/(glfw|imgui)|glm-master/(doc|test|util)/"
CHANGES = [(r'("renderer_commit": )"[0-9a-f]+"', r'\1"withheld"'), (r"\bcsi-gpu\b", "capture-gpu"), (re.escape(f"{ROOT}/"), "")]
COMMON = {"university", "institute", "department", "germany"}
PATHS = [r"/home/\w", r"/root/", r"/Users/\w", r"/tmp/\w"]


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()


def names():
    """Words that tell who wrote this."""
    author = re.search(r"\\author\{(.*?)\}\n", (ROOT / "paper" / "main.tex").read_text(), re.S).group(1)
    account = git("config", "user.name") + " " + git("config", "user.email").split("@")[0]
    address = re.sub(r"\.git$", "", git("remote", "get-url", "origin")).rstrip("/").split("/")[-2:]
    words = {w for w in re.split(r"[^A-Za-z0-9]+", f"{author} {account} {address[0]}") if len(w) > 2 and w.lower() not in COMMON}
    return sorted(words | {address[1]})


def results(paper, own):
    """The folders that the figures, the tables and the claims are made from."""
    text = "".join(f.read_text() for f in own)
    folders = {Path(f).parts[2] for f in git("ls-files", "benchmarks/results").splitlines()}
    named = lambda f: re.search(rf"\b{f}\b", text)
    if paper == "paper2":  # all of its folders but own_light are called light_..., and its scripts may call light_subject "subject"
        return sorted(f for f in folders if f == "own_light" or f.startswith("light_") and (named(f) or re.search(rf"[\"']{f[6:]}[\"']", text)))
    return sorted(f for f in folders if named(f))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paper", nargs="?", default="paper", choices=list(PAPERS))
    ap.add_argument("--also", nargs="*", default=[], help="more words that must not appear")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    top, own, scripts, without = PAPERS[args.paper]
    own, out = [ROOT / args.paper / f"{s}.py" for s in own.split()], args.out or ROOT / args.paper / f"{top}.zip"
    for f in own:
        if not f.is_file():
            print(f"note: there is no {f.relative_to(ROOT)}")
    own = [f for f in own if f.is_file()]
    patterns = [*PATTERNS, *(str(f.relative_to(ROOT)) for f in own), *(f"benchmarks/{s}.py" for s in scripts.split()), *(f"benchmarks/results/{r}/*" for r in results(args.paper, own))]
    if git("status", "--porcelain", "--untracked-files=no"):
        print("note: there are changes that are not committed; the archive has the files as they are now")
    files = [f for f in git("ls-files", *patterns).splitlines() if not re.search(WITHOUT + without, f)]
    words = names() + args.also
    look_for = lambda words: re.compile("|".join([*(rf"\b{re.escape(w)}\b" for w in words), *PATHS]), re.I)
    forbidden, in_binary = look_for(words), look_for([w for w in words if len(w) > 4])  # three letters turn up in any picture
    print(f"looking for {', '.join(words)}, and for paths of a machine")
    found, contents = [], {}
    for f in files:
        data = (ROOT / f).read_bytes()
        if b"\0" not in data[:4096]:
            text = data.decode("utf-8", "surrogateescape")
            for old, new in CHANGES:
                text = re.sub(old, new, text)
            data = text.encode("utf-8", "surrogateescape")
        contents[f] = data
    contents["README.md"] = (ROOT / args.paper / "CODE.md").read_bytes()
    for f, data in contents.items():
        for where, text in ((f"the name {f}", f), (f, data.decode("latin-1"))):
            rule = in_binary if b"\0" in data[:4096] else forbidden
            found += [f"{where}: ...{text[max(0, m.start() - 40):m.end() + 20]!r}" for m in rule.finditer(text)][:3]
    if found:
        print("\n".join(found[:40]), file=sys.stderr)
        raise SystemExit(f"{len(found)} places tell who wrote this; nothing was written")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f, data in sorted(contents.items()):
            info = zipfile.ZipInfo(f"{top}/{f}", date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, (0o755 if data[:2] == b"#!" else 0o644) << 16
            z.writestr(info, data)
    print(f"{out.name}: {len(contents)} files, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
