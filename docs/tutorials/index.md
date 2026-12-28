# Getting started

```bash
pip install "ops-dossier @ git+https://github.com/areed145/dossier"
dossier demo        # http://localhost:8106: a made-up oilfield's drawing, procedure and work orders
```

The demo has a made-up oilfield, and a stand-in for Lattice, so nothing else has to run.

1. **To settle** shows what needs a person. The drawing says "SWD PUMP", which nobody has registered under that name. Open the
   link to see it on the drawing, go back, and choose SWD-P.

    ![To settle: two names and a connection that wait for a person](../assets/web-settle.png)

2. The drawing also has a line from SCS to W-104 that Lattice lacks. Add it, or leave it out.
3. **Documents** has the drawing. What Lattice knows is green, what waits is amber, and gray isn't in Lattice.

    ![A drawing with a box on each tag](../assets/web-drawing.png)

4. **Search** for `strainer`: the procedure and two work orders have it, each with its place.

Next, [set a site of your own up](../how-to/set-a-site-up.md).
