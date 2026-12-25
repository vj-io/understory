# Fonts for the synthetic records

`scripts/make_synthetic_docs.py` uses the files below when they are here, and installed system families
(macOS) when they are not. They come from the `google/fonts` repository under the SIL Open Font License;
keep each licence file beside its font. **They have not been downloaded yet.** To fetch them, from the repository root:

```bash
base=https://raw.githubusercontent.com/google/fonts/main/ofl
for f in NotoSans NotoSansKannada NotoSansMalayalam NotoSansTamil; do
  d=$(echo "$f" | tr '[:upper:]' '[:lower:]')
  curl -fL "$base/$d/$f%5Bwdth%2Cwght%5D.ttf" -o "data/fonts/$f.ttf"
  curl -fL "$base/$d/OFL.txt" -o "data/fonts/OFL-$f.txt"
done
```

All eight URLs answered a HEAD request with 200 on 2026-12-25 (fonts 2.0 MB, 0.6 MB, 0.5 MB and 0.3 MB;
licences 4 KB each). After fetching, look at one rendered record per script before using them.
Without these files the script depends on macOS system families; other systems were not tested.
