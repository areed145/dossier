# Names and things

A site's setup has **patterns** for the names people write, such as `W-\d{3}`. For each name found, Dossier asks Lattice:

1. **Lattice has a thing with exactly that identifier.** The name is `matched`, and nobody is asked.
2. **Some thing is close enough** (`ask_from`, 0.75). The name is `waiting`, and a person picks one, or says that it names no
   thing.
3. **Nothing is close.** The name is `unknown`. That is worth knowing too: a well on the drawing that isn't in the register.

## What a person's answer does

Dossier gives Lattice a record of its own for the name, and Lattice's decision that this record is that thing. From then on
any piece can look the name up in Lattice, and the answer holds for later versions of the document. It can be taken back.

The question is asked in Dossier and not in Lattice's review queue, because the person has to see the drawing to answer it.
The answer is kept in Lattice, because Lattice is where identity is.

Agents can't answer. A caller whose name starts with `agent:` or `service:` is refused. That is a rule about honest callers,
not a lock: whoever has the token can write any name.

A matched name is also what [Lattice gets a copy](copies.md) of a thing's key facts by.

## Connections

A line on a drawing joins two names. Once both are matched, Dossier looks for a relation between them in Lattice. If there is
none, the connection waits for a person. Accepted, it is a relation in Lattice, of the type the setup gives for those two
kinds. Lattice's impact and Dispatch's cases then follow it like any other.
