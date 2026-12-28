# Reading Excel and CSV files

Dossier reads what such a file has in it, and says under the document's problems what it left out. It works nothing out and
corrects nothing.

## Excel and CSV

The `rows` reader makes one fact of each row, such as `Permit: P-1; Well: W-101; Until: 2027-03-01`. Its place is the sheet and
the row's key.

- **The columns' names.** With `key` or `names` in the setup, the names are in the first row that has all of those columns, so a
  title above the table does no harm. Without them, the first row that isn't empty has the names. Columns are needed by name: when
  one is gone, the file isn't read, and the last version that was stays.
- **The key.** A key keeps a row the same fact when rows are added above it. Two rows with the same key stop the file from being
  read. A row without one, such as a total, is left out and told. Without a `key` in the setup, a row goes by its number.
- **Sheets.** Those in `sheet` are read. Without it, the first is, and the names of the others are told.
- **Formulas.** Dossier shows the value that was saved with the file, and tells which formulas have none.
- **CSV.** Commas, semicolons, tabs and `|` are told apart by themselves. A file that isn't UTF-8 is read as Windows text, and
  that is told.

A file with a password, or in the format from before 2007 (`.xls`), isn't read, and the document's page says why.
