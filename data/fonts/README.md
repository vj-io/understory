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

The `NotoSans` and `NotoSansKannada` file names were checked against the repository listing (2.0 MB and
0.6 MB); the Malayalam and Tamil names follow the same pattern and were not checked. After fetching, look at
one rendered record per script before using them.
