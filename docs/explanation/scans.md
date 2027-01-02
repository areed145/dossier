# Reading scans and photos

A scanned page is a picture: there are no letters in the file. Dossier recognizes them on its own computer with
[RapidOCR](https://github.com/RapidAI/RapidOCR), which is free and brings its models with it. Nothing is sent anywhere. The Docker
image has it, and elsewhere it is the extra `ops-dossier[scan]`, some 300 MB. Without the extra, a page says that it needs it.

The `text` and `drawing` readers do this by themselves for the pages of a PDF that are pictures, and for picture files: PNG, JPEG
and TIFF.

## What comes out

- **Text** has its sections, by headings that are larger, numbered, or stand apart from the text above them. Tables are read by
  what stands under what, so their rows are facts too.
- **A drawing** has its tags, tables and notes, each with its box. It has **no connections**, because its lines are only a picture.
- A page that lies on its side, stands on its head or is a little askew is read as if it were straight.

## How far to trust it

Every fact from a picture ends its place with *read from a picture*, in Dossier and wherever another piece quotes it, and the
document says which pages were recognized. **Look at the page before you rely on a name or a number.**

Tried on made-up pages, turned a little, blurred and speckled as scans are, with 1,008 tags such as `W-101` in each row:

| Scan | Tags missed | Read as another tag that could exist |
|---|---|---|
| 200 dots per inch | 0.3 % | None |
| 150 dots per inch, worse print | 0.9 % | None |
| 110 dots per inch, like a fax | 9 % | None |

A digit that stands alone, such as a `1` in a table, is missed at times too. When a row of a table has a cell with nothing
recognized in it, the document says so.

A name was missed rather than taken for another. This was print, and no real document yet: handwriting and stamps will do
worse. The recognition's own `confidence` is kept with each fact, and says little: it was as high for a misread tag as for the
others. A page scanned at fewer than 140 dots per inch is told as such.

A page that some scanner already put text behind is read from that text, and marked the same way. That needs no extra.

## Recognized once, read anywhere

A scan that never changes can be recognized on a computer that has the memory, and read by a Dossier that doesn't:

```bash
dossier recognize sheet.png sheet.pdf   # needs the extra scan
```

`sheet.pdf` has the same picture with the text behind it, as many scanners make it, so a person can search it too. Put it in the
folder in place of the picture. On fourteen made-up drawings the same things were found on both. What is lost is the recognition's
`confidence`, and a letter outside Western European ones becomes the same letter without its accent, or `?`.

## What it takes

About 5 seconds for a page of A4, three times that for one on its side, and a minute for a sheet of A1, once for each version of a
document. It uses two processor cores and up to 2.7 GB of memory while it reads, one page at a time. Other new documents wait.
