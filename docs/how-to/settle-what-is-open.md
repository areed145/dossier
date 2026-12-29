# Settle what is open

Open the web page, or ask the API with `by` set to your name.

| What waits | You say | Then |
|---|---|---|
| A name | Which thing it is, or that it names none | Lattice knows the name from then on |
| A connection | That it is so, or not | It becomes a relation in Lattice, or is left out |
| A held version | Let it through, or refuse it | It is the current one, or the one before stays |
| Most of a source's documents, all missing | That they are gone, or nothing, when a disk is only away | Lattice's copies are taken back, or nothing changes |

```bash
curl "http://localhost:8106/api/names?state=waiting"
curl -X POST -H "Content-Type: application/json" -d '{"entity": "lt-…", "by": "Sam"}' \
  http://localhost:8106/api/names/name_…/decide
```

To change your mind, decide again. A name decided with no `entity` names nothing, and Lattice forgets it. An accepted connection
decided with `accept: false` is taken out of Lattice again.
