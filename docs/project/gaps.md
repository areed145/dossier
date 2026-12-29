# Gaps

- **Tried on made-up documents only.** The drawings were made for the exercises, by a program whose output is tidy. A real
  one will find lines that don't quite meet and symbols not seen before.
- **Scans have no connections.** Their text is recognized, with a letter wrong now and then, and the lines on a scanned drawing aren't
  followed. Not tried on a real scan, on handwriting or on stamps.
- **No DWG files, and no Word or Excel files from before 2007.** Save them as PDF, `.docx` or `.xlsx`, or add a reader.
- **Word files show no page,** because a Word file doesn't say where its pages break. Headers, footers, footnotes, comments and
  pictures in them aren't read.
- **A sheet is one table.** Two tables side by side on a sheet read as one, and charts and cell comments aren't read.
- **Maps are GeoJSON and zipped shapefiles only.** No KML, GeoPackage or file geodatabase. A shape is a point, a line or an area:
  no collections of them, and no heights. The web page lists a map's features and draws none.
- **What is copied to Lattice comes from tables,** and from a map's features. A value in a sentence, such as "rated at 300 hp", isn't copied.
- **Search is by words,** with every word needed. No ranking, and no search by meaning.
- **One token for everything.** Whoever has it can read every project and can settle names as anyone. Don't put documents in it
  that some of its users mustn't see.
- **Tables are read whole each time,** up to 20,000 rows. A large table needs a view.
  One that changes at every look is kept whole each time, about 16 MB for 20,000 rows: look at it less often, with `every`.
- **The MCP server has no token.** It listens on this computer only, unless `--host` says otherwise.
- **No sign-in and no terminal console.**
