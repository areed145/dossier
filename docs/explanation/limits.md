# Limits in documents

A drawing says that the level of tank SWD alarms at 85 % and trips at 95 %. Sigint is set to alert at 75 %. Both can be right, but
somebody should see that they differ. So Dossier gives the limits it finds, and Sigint shows them beside its own.

**A document never sets an alarm.** A person takes a limit or turns it down, in Sigint, and Sigint keeps the answer.

## Which values are limits

The site's setup says so, for the rows of a table:

```yaml
documents:
  - match: "drawings/*.pdf"
    type: drawing
    reader: {type: drawing}
    limits:
      - {thing: SERVICE, where: {SERVICE: "Level of .*, high"}, reading: level, high: [ALARM, TRIP], unit: UNIT}
```

- **The thing** is the one name in the column `SERVICE`. With two names in it, or none, the words as a whole are the name, and wait for
  a person like any other.
- **The reading** is called what Sigint calls it, its role. A list with many readings has a column for it: `reading_in`.
- **The value** has to be a number, such as `85` or `1,450`. For anything else no limit is taken, and the version's problems say so.
  Two values for one limit in the same document give none.
- **The unit** is copied as it is written. Nothing is converted.

## What is served

`GET /api/limits` has every limit of a thing that is [matched](names.md), with its place in the document. Its `id` stays the same in the
document's later versions, so that a person's answer still belongs to it when the value changes. A limit is served as long as the
document says it, and its source has the document.

What is read from a picture is served too, and its `cite` says so. Look at the page before you take one: an 85 may be a 35.
