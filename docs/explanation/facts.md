# Documents, versions and facts

A **record source** is a folder or a database. Each file in the folder, and each table of the database, is a **document**.
Each time its bytes change it has a new **version**, and a **reader** turns the version into **facts**.

| Kind of fact | From | Its place |
|---|---|---|
| `tag` | A name on a drawing | Page and box |
| `connection` | A line on a drawing between two things | Page and box |
| `table_row` | A row of a table on a drawing | Page and box |
| `note` | A text on a drawing that isn't a tag | Page and box |
| `passage` | A section of a procedure or manual | Page and box, or line; and its heading |
| `row` | A row of a database table | Its key |
| `feature` | A point, line or area in a map file | Its label or number |

Only the facts of the **current** version are found by a search. Dossier keeps its own copy of the last ten versions, so a
citation can still be opened after the file has changed.

## When something is wrong

- **A version that says less than half of what the last one did is held.** An export that stopped halfway looks just like
  this. The last version counts until a person lets the new one through. When a newer one is read before anyone has, the held one
  is passed over.
- **A file that can't be read** leaves the last version in place, and says why. Files are read in a process of their own, with a limit
  on [memory and time](../reference/configuration.md), so one that needs too much of either is only a file that can't be read. It is
  read again when it changes, or when the limits do.
- **A source that can't be reached** changes nothing. Only a source that answers, and no longer has a document, marks it as
  gone. What it said is kept.
- **More than half of a source's documents missing at once** is more like a disk that isn't there. They count until they are back, or
  a person says that they are gone.
- **A source or a site that is taken out of the setup** has its documents marked as gone, and Lattice's copies are taken back.

A better reader, or new name patterns in the setup, read every document again.
