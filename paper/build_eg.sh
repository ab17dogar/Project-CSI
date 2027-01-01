#!/bin/bash
# A version in the layout of Eurographics: ./build_eg.sh egsr, ./build_eg.sh poster, or for the second paper ./build_eg.sh ../paper2/egsr
# Fetches the official style files on first use. They are not ours to redistribute, so git ignores them.
set -e
cd "$(dirname "$0")"
if [ ! -f egstyle/egpubl.cls ]; then
  curl -fsSL https://www.eg.org/wp/wp-content/uploads/2024/12/egPublStyle-cgf.zip -o egstyle.zip
  unzip -qjo egstyle.zip '*.cls' '*.sty' '*.fd' '*.bst' '*/orcid.pdf' -d egstyle
  rm egstyle.zip
fi
export TEXINPUTS=.:$PWD/egstyle: BSTINPUTS=.:$PWD/egstyle:
cd "$(dirname "$1")"
name=$(basename "$1")
pdflatex -interaction=nonstopmode "$name" > /dev/null || true
bibtex "$name" | grep -i "warning\|error" || true
pdflatex -interaction=nonstopmode "$name" > /dev/null || true
pdflatex -interaction=nonstopmode "$name" | grep -E "^!|Output written|undefined|Overfull" | sort | uniq -c
