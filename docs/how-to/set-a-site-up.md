# Set a site up

Where the files and databases are is the node's business. What is in them is the site's.

1. **In the node's file**, give each folder and database a name. A setup can use only these.

    ```yaml
    folders: {northfield: /srv/northfield/documents}
    databases: {northfield-cmms: "${CMMS_URL}"}      # sqlite:///path, or postgresql://
    lattice: {url: "http://lattice.local:8095", token: "${LATTICE_TOKEN}"}
    ```

    Give Dossier a database login that can only read. It asks Postgres for a read-only connection, and opens SQLite as
    read-only, but the login is the real lock. A SQLite
    database in WAL mode can't be opened from a folder that Dossier can't write to: give it a copy, made with
    `sqlite3 live.db ".backup copy.db"`.

2. **Write the site's setup:**

    ```yaml
    namespace: field
    names:
      scheme: element
      prefix: northfield/
      patterns: ['W-\d{3}', '[NS]CS(-[ABC]|-GD)?', 'SWD( PUMP|-P)?', 'PAD-\d', 'TWR-[NS]']
    sources:
      - name: documents
        type: folder
        at: northfield
        documents:
          - match: "drawings/*.pdf"
            type: drawing
            reader: {type: drawing, through: ['(FCV|XV)-\d+'], instruments: ['[LP]T-\d+'], lines: ['\d+"-\w+-\d+-\w+']}
          - {match: "procedures/*", type: procedure, reader: {type: text}}
      - name: cmms
        type: database
        at: northfield-cmms
        tables:
          - {table: work_orders, type: work order, title: Work orders, key: [number], names: [equipment]}
    connections:          # which relation a line on the drawing is, from what it joins
      - {start: station, end: well, relation: lift_gas_from, backward: true}
      - {start: well, end: tank, relation: water_to}
      - {start: tank, end: pump, relation: emptied_by}
    ```

3. **Check it, then send it:**

    ```bash
    dossier --config dossier.yaml check --setup northfield.yaml
    yq -o json northfield.yaml | curl -X PUT --data @- -H "Content-Type: application/json" \
      -H "Authorization: Bearer $DOSSIER_TOKEN" http://localhost:8106/api/setups/northfield
    ```

Sending a setup looks at the sources at once, and then every five minutes (`every`).

`connections` says which relation in Lattice a line is, from the kinds it joins. `backward: true` is for a relation that points
against the arrow: gas flows from the station to the well, and the well has `lift_gas_from` the station.
