#!/bin/bash
# A version in the layout of Eurographics: ./build_eg.sh egsr    (or poster, once it is there)
# Fetches the official style files on first use. They are not ours to redistribute, so git ignores them.
set -e
cd "$(dirname "$0")"
if [ ! -f egstyle/egpubl.cls ]; then
  curl -fsSL https://www.eg.org/wp/wp-content/uploads/2024/12/egPublStyle-cgf.zip -o egstyle.zip
  unzip -qjo egstyle.zip '*.cls' '*.sty' '*.fd' '*.bst' '*/orcid.pdf' -d egstyle
  rm egstyle.zip
fi
export TEXINPUTS=.:egstyle: BSTINPUTS=.:egstyle:
pdflatex -interaction=nonstopmode "$1" > /dev/null || true
bibtex "$1" | grep -i "warning\|error" || true
pdflatex -interaction=nonstopmode "$1" > /dev/null || true
pdflatex -interaction=nonstopmode "$1" | grep -E "^!|Output written|undefined|Overfull" | sort | uniq -c
