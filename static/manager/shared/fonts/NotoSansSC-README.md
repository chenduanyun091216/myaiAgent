# PDF Chinese font

`NotoSansSC-Regular.ttf` is a static Regular (weight 400) instance of the
Google Fonts Noto Sans SC variable font, distributed under SIL OFL 1.1.
The original copyright and license are in `NotoSansSC-OFL.txt`.

- Source: https://github.com/google/fonts/tree/main/ofl/notosanssc
- Original: https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf
- Original SHA-256: `a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da`
- Bundled static font SHA-256: `226adc8e760c60d2a5e3a48a1a4b0b7a7c6f8498489723e87d48ded34c6f941c`
- Generated on 2026-10-28 with fontTools 4.59.1:

```python
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

font = TTFont("NotoSansSC-variable.ttf")
font = instantiateVariableFont(font, {"wght": 400}, inplace=True, updateFontNames=True)
font.save("NotoSansSC-Regular.ttf")
```

The application embeds only the used glyphs in generated PDFs. Ship this font
with the application; no font download, fontTools dependency, or system Chinese
font is required at runtime. Rebuilding may change the font's build timestamp.
