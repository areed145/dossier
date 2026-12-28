# Reading drawings

A PDF from a drawing program has its lines, shapes and letters in it as they were drawn. The `drawing` reader uses those and
no model, so the same drawing always gives the same facts, and it costs nothing.

It finds the tags by the site's patterns, takes each symbol that holds or touches a tag as that thing, and follows the lines
from it. An arrowhead gives the direction. A line that passes a valve is joined *through* it. Where many lines share one
header, a connection has only the valves on the shortest way between its two ends. Lines that only cross aren't joined.

It never says what it can't see:

- A page that is a picture, such as a scan, has its tags, tables and notes recognized, and no connections. See
  [Reading scans and photos](scans.md).
- A drawing whose letters are drawn as lines has no tags, and says so.
- Symbols it doesn't know are lines and shapes to it. It names no equipment types.

It has been tried on two drawings made for the exercises, and on no real one yet. See [Gaps](../project/gaps.md).
