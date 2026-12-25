# Fonts for the synthetic records

`scripts/make_synthetic_docs.py` renders the sample records with these four variable fonts, so every machine
draws the same picture. They come from the [`google/fonts`](https://github.com/google/fonts) repository under the
SIL Open Font License 1.1; each licence file is beside its font. Fetched on 2026-12-25, unmodified, with:

```bash
base=https://raw.githubusercontent.com/google/fonts/main/ofl
for f in NotoSans NotoSansKannada NotoSansMalayalam NotoSansTamil; do
  d=$(echo "$f" | tr '[:upper:]' '[:lower:]')
  curl -fL "$base/$d/$f%5Bwdth%2Cwght%5D.ttf" -o "data/fonts/$f.ttf"
  curl -fL "$base/$d/OFL.txt" -o "data/fonts/OFL-$f.txt"
done
```

One record per script was looked at after fetching. Without the files the script falls back to macOS families.
