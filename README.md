# Chuckmanna

![Chuckmanna, a handwriting font for words and maths](documentation/hero.png)

Chuckmanna is a free, open source handwriting font for words and maths. Text, symbols and LaTeX formulas all look like they were written with the same pen, so notes, lessons, slides and worksheets stay in one hand.

- **Six styles:** Light, Regular and Bold, each with an italic
- **Over 3,900 characters:** Latin (including Vietnamese), Cyrillic, Greek, arrows and maths symbols
- **Real maths layout:** fractions, roots, brackets, sums and integrals grow and line up properly, using an OpenType MATH table
- **Ready to use:** TTF, OTF and WOFF2 files for apps, LaTeX and websites

**Jump to:** [Samples](#samples) · [Install](#install) · [LaTeX](#use-it-in-latex) · [Web](#use-it-on-the-web) · [Build](#build-from-source) · [Credits](#credits) · [License](#license)

## Samples

### Styles

![The same sentence in Light, Light Italic, Regular, Italic, Bold and Bold Italic](documentation/styles.png)

### Text

![Two short paragraphs about why the sky is blue, with bold and italic words](documentation/text.png)

### Sizes

![Lines of text from 96 pixels down to 16 pixels](documentation/sizes.png)

### Letters, numbers and punctuation

![Capital and small letters, numbers, punctuation and accented letters](documentation/characters.png)

### Languages

![Short phrases in English, French, German, Spanish, Polish, Turkish, Vietnamese, Russian and Ukrainian](documentation/languages.png)

### Greek and symbols

![Greek letters, set and logic symbols, arrows, circled numbers and script letters](documentation/symbols.png)

### Maths

These formulas were typeset with LuaLaTeX.

![Calculus: derivatives, integrals, limits and sums](documentation/maths-calculus.png)

![Algebra: the quadratic formula, binomials, matrices and cases](documentation/maths-algebra.png)

![Science: physics, statistics and chemistry formulas](documentation/maths-science.png)

Roots, brackets and large symbols have taller drawings of their own, so they grow without getting thicker:

![Roots, brackets, integrals and sums at growing heights](documentation/maths-growing.png)

## Install

**[Download Chuckmanna 1.0 (zip)](https://github.com/GaurabPrasai/chuckmanna/archive/refs/tags/v1.0.zip)**, unzip it and open the `fonts` folder. It holds every style in three formats:

| Folder | Use it for |
| --- | --- |
| `ttf` | Windows, and most apps |
| `otf` | LaTeX, macOS and design apps |
| `woff2` | Websites |

- **Windows:** select the `.ttf` files, right-click and choose **Install**.
- **macOS:** open the `.otf` files and choose **Install** in Font Book.
- **Linux:** copy the `.otf` files to `~/.local/share/fonts` and run `fc-cache -f`.

Install either the TTF or the OTF files, not both.

## Use it in LaTeX

Use LuaLaTeX with `unicode-math`, and copy `fonts/otf` from the download into the same folder as your document, as `otf`:

```latex
\documentclass{article}
\usepackage{amsmath}
\usepackage{unicode-math}

\setmainfont{Chuckmanna-Regular}[
  Path = otf/, Extension = .otf,
  ItalicFont = Chuckmanna-Italic,
  BoldFont = Chuckmanna-Bold,
  BoldItalicFont = Chuckmanna-BoldItalic]
\setmathfont{Chuckmanna-Italic}[Path = otf/, Extension = .otf]

\begin{document}
Euler's identity is $e^{i\pi} + 1 = 0$.
\[ \int_0^\infty e^{-x^2}\,dx = \frac{\sqrt\pi}{2} \]
\end{document}
```

## Use it on the web

```css
@font-face {
  font-family: "Chuckmanna";
  src: url("woff2/Chuckmanna-Regular.woff2") format("woff2");
}
@font-face {
  font-family: "Chuckmanna";
  font-weight: 700;
  src: url("woff2/Chuckmanna-Bold.woff2") format("woff2");
}

body, math {
  font-family: "Chuckmanna", sans-serif;
}
```

Formulas written in MathML use the font's maths layout on their own. A converter such as [Temml](https://temml.org) turns LaTeX into MathML.

### Drawing big symbols yourself

Making `∫`, `∑`, `√` or a bracket bigger by raising the font size also makes its strokes thicker. The font includes taller drawings made with the same pen. Browsers and LaTeX choose them automatically. If you place symbols yourself, for example on a canvas, [`sizes.json`](fonts/sizes.json) lists the taller versions of each symbol, smallest first, as characters to draw at the normal font size.

## Build from source

You need Python 3.9 or newer. The steps are the same on Windows, Linux and macOS:

```
pip install -r requirements.txt
python build_font.py fonts
```

`symbols.py` holds the hand-drawn symbols as pen strokes, `build_font.py` turns them into fonts, and `sources` holds the fonts that Chuckmanna is built from.

## Credits

Chuckmanna builds on two open source fonts:

- **[Shantell Sans](https://github.com/arrowtype/shantell-sans)** is the base font. The ordinary letters, numbers and punctuation come from it, with adjusted weights. Its concept and creative direction are by Shantell Martin, type design and font development by Arrow Type, and Cyrillic design by Anya Danilova. Copyright 2022 The Shantell Sans Project Authors.
- **[Noto Sans Math](https://github.com/notofonts/math)** provides the rarer maths symbols, softened to match. Copyright 2022 The Noto Project Authors.

The Greek letters, common maths symbols, stretching brackets and maths layout were made for Chuckmanna.

Chuckmanna is an independent project. It is not affiliated with or endorsed by the makers of these fonts.

## License

Chuckmanna is licensed under the [SIL Open Font License, Version 1.1](OFL.txt). You can use, change and share it for free, including in commercial work and bundled inside apps. You can't sell the font files on their own, and changed versions must stay under the same license. There is a plain-language FAQ at [openfontlicense.org](https://openfontlicense.org).

## Pronunciation

Chuckmanna is pronounced **/tʃʌkˈmʌnnə/** (chuck-MUN-na). Those who butcher it shall be banished to the shadow realm.
