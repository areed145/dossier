# What Lattice gets a copy of

Somebody who opens a pump in Lattice wants its maker, model and serial number there, and not a search through documents. So a
site's setup can name a few values that Dossier copies to Lattice. **Nothing else is copied.** The documents, and everything they
say, stay here.

```yaml
tables:
  - table: equipment
    type: equipment
    key: [tag]
    names: [tag]
    copies:
      - {thing: tag, take: {manufacturer: maker, serial_number: serial}}
documents:
  - match: "datasheets/*.pdf"
    type: datasheet
    reader: {type: drawing}
    copies:
      - {title: "^Datasheet", where: {ITEM: Motor power}, take: {motor_power: [LARGEST, UNIT]}}
```

`take` has Lattice's attribute first and the column second. In a list, `thing` is the column that names each row's thing. A
datasheet is about one thing, so `title` is a pattern for the line that names it, and `where` picks a row.

## What reaches Lattice

- **Only for a thing that is known.** The name is [matched](names.md) by its identifier, or a person said which thing it is.
- **Under the source it is from.** What the record source `cmms` says is `dossier.cmms` in Lattice, and what the folder `documents`
  says is `dossier.documents`. The record's key says which document, and `GET /api/facts?copied=true&entity=<id>` has the facts, each with
  its place.
- **With its date:** when Dossier first read a version that says it. A table where one row changed gives that one thing a new date.
- **As long as it is said.** A changed row changes the value. One that is no longer there takes it away, and so does a
  document that its source no longer has.

## Where two sources differ

Lattice lists the difference as a conflict, and shows the value of the source that comes first in the ontology's `source_priority`,
such as `[dossier.cmms, dossier.documents]`. Without one it shows the newest. Dossier keeps both.

A document that contradicts itself, with two serial numbers for one pump, gives Lattice neither. The version's problems say so. The
same goes for a title that names no thing, or two.

## What isn't copied

- **Limits,** such as a trip setting. A drawing, a procedure and the control system can each be right about their own, and Lattice
  would have to choose. See [one tank, three pieces](scope.md#one-tank-three-pieces).
- **Readings.** They are the historian's.
- **What was read from a picture,** unless the rule says `pictures: true`. A 3 can be read as an 8, and nobody would see it in a serial
  number.
