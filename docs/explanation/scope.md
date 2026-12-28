# Principle and scope

!!! abstract "The guiding principle"
    **Dossier owns what documents and other systems say, and where they say it.** **It owns nothing about whether it is
    true, which thing is meant, or what to do about it.**

## The test

Ask these in order. The first "yes" decides.

1. **Does it say which things exist, or how they connect?** It belongs to Lattice. A table that *is* a list of equipment
   loads straight into Lattice.
2. **Is it a reading, or an alarm or event with a time from a control system?** It belongs to the historian and Sigint.
3. **Is it work that people of this site do now?** It belongs to Dispatch.
4. **Is it something a document or another system says *about* things**, that a person would want to look up at its
   source? **It belongs in Dossier.**

A shorter test: *if the useful answer is "page 1 of the drawing says so", it is Dossier's.*

## One tank, three pieces

A drawing says that the level of tank SWD alarms at 85 % and trips at 95 %. Sigint is set to alert at 75 %.

- **Lattice** knows that SWD is a tank, and which wells and pump it is joined to.
- **Sigint** watches the level, and owns the 75 %, because that is its own judgment of when to speak.
- **Dossier** has the 85 % and the 95 %, with the drawing, its version and the box on the page.

All three numbers are right, because they answer different questions. In Lattice, the 85 % would be a value of the tank that
some source set, and Lattice would have to choose one. In Sigint it would be an alert nobody asked for. Here it is what the
drawing says, and a difference that a person can see.

## Why it isn't part of Lattice

Lattice keeps one present record for each source and thing, and chooses the best value among them. Its own scope leaves out
work orders, connectors, and finding names in text. What a document says needs what Lattice has no place for: versions, a
place on a page, and sentences that are about several things or none.

## Why it isn't part of Sigint

Sigint's own test is "if the answer would be the same with no history, it isn't Sigint's". What a drawing says doesn't
depend on any reading.

## Why it isn't part of Seer

Seer reasons, with a model, and says what it thinks. Dossier copies, and says what is written. People, Lattice and
Conn need the second without the first.

## In scope

Record sources and their readers, versions, facts with their place, names in facts, asking a person where Lattice isn't sure,
and serving all of it.

## Out of scope

| Belongs elsewhere | Whose |
|---|---|
| Which thing a name is: the answer, and keeping it | Lattice |
| Drawing a map | Conn |
| Whether a limit in a document should be an alarm | Sigint, when a person says so |
| Doing what a procedure says | Dispatch |
| Changing anything in a system that was read | Nobody, through Dossier |
| Answering a question from several documents | Seer |
