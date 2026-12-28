# Add a reader or a source

Both are plug-ins: a package with an entry point.

```toml
[project.entry-points."dossier.readers"]
sheet = "my_package:SheetReader"
```

```python
from dossier.models import Spot
from dossier.readers import CannotRead, Found, Names, Read


class SheetReader:
    version = "1"  # change it when the same file would be read differently

    def __init__(self, first_row: int = 1) -> None:  # the options in a setup's `reader`
        self.first_row = first_row

    def read(self, content: bytes, media: str, names: Names) -> Read:
        if not content.startswith(b"PK"):
            raise CannotRead("it isn't a spreadsheet")
        return Read([Found("row", "text as it stands", Spot(row="1"), names.said("text as it stands"))])
```

A reader copies what is there. It must not add, correct or guess, and it puts what it could not read in `problems`. It isn't told
which things exist.

A source is in `dossier.sources`, takes `(rule, cfg)` and has `items()`, which gives an `Item` for each document. It raises
`SourceAway` when it can't be reached, so that nothing is taken as gone. It must only read.
