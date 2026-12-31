#!/usr/bin/env python3
"""The code of Everything Emits for its reviewers, without names: paper/everything-emits-code.zip.

    python3 paper/make_code_archive.py
    python3 paper/make_code_archive.py --also WORD ...    # more words that must not appear

Committed files only: the renderer, the experiments and the numbers behind the paper, with CODE.md as the README. No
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
OUT, TOP = ROOT / "paper" / "everything-emits-code.zip", "everything-emits-code"
SCRIPTS = """bias_check capture_rooms capture_views common field_study insertion_study light_directions material_study near_study noise_images overlap_study
             plot_convergence point_check real_rooms train_gaussians trained_rooms""".split()
PATTERNS = ["CMakeLists.txt", "environment-gpu.yml", "src/*", "tests/*", "tools/*.cpp", "paper/make_figures.py", "paper/check_claims.py", "benchmarks/splat_cpu.cpp",
            "benchmarks/scenes/cornell_box.xml", "benchmarks/scenes/veach_mis.xml",  # for the tests
            *(f"benchmarks/{s}.py" for s in SCRIPTS)]
WITHOUT = r"src/gui/|src/3rdParty/(glfw|imgui)|glm-master/(doc|test|util)/|test_light_bounds\.py"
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


def results():
    """The folders that the figures, the tables and the claims are made from."""
    text = "".join((ROOT / "paper" / f).read_text() for f in ("make_figures.py", "check_claims.py"))
    folders = {Path(f).parts[2] for f in git("ls-files", "benchmarks/results").splitlines()}
    return sorted(f for f in folders if re.search(rf"\b{f}\b", text))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--also", nargs="*", default=[], help="more words that must not appear")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    if git("status", "--porcelain", "--untracked-files=no"):
        print("note: there are changes that are not committed; the archive has the files as they are now")
    files = [f for f in git("ls-files", *PATTERNS, *(f"benchmarks/results/{r}/*" for r in results())).splitlines() if not re.search(WITHOUT, f)]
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
    contents["README.md"] = (ROOT / "paper" / "CODE.md").read_bytes()
    for f, data in contents.items():
        for where, text in ((f"the name {f}", f), (f, data.decode("latin-1"))):
            rule = in_binary if b"\0" in data[:4096] else forbidden
            found += [f"{where}: ...{text[max(0, m.start() - 40):m.end() + 20]!r}" for m in rule.finditer(text)][:3]
    if found:
        print("\n".join(found[:40]), file=sys.stderr)
        raise SystemExit(f"{len(found)} places tell who wrote this; nothing was written")
    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f, data in sorted(contents.items()):
            info = zipfile.ZipInfo(f"{TOP}/{f}", date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, (0o755 if data[:2] == b"#!" else 0o644) << 16
            z.writestr(info, data)
    print(f"{args.out.name}: {len(contents)} files, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
