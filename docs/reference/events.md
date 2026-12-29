# Events on Relay

Written to the outbox with the change, and published as `records.<site>.<kind>.<event>`. Each has the `site` it is about and
its `namespace`.

| Kind | When |
|---|---|
| `records.site.set_up` | What a site has Dossier read was set or changed |
| `records.site.taken_down` | Dossier stopped reading for a site |
| `records.document.read` | A new version of a document was read, and is the current one |
| `records.document.held` | A new version says far less than the one before, and waits for a person |
| `records.document.failed` | A new version could not be read |
| `records.document.let_through` | A person let a held version through |
| `records.document.refused` | A person refused a held version |
| `records.document.gone` | A source no longer has a document |
| `records.document.back` | A source has a document again that was gone |
| `records.names.waiting` | Names in a document wait for a person to say which things they are |
| `records.name.decided` | A person said which thing a name is, or that it is none |
| `records.connection.waiting` | A drawing joins two things, and Lattice has nothing between them |
| `records.connection.accepted` | A person said that a connection is so, and Lattice has it now |
| `records.connection.refused` | A person left a connection out |

The schemas are in `examples/kinds/records.yaml`. Register them at the hub, and add `records` to Relay's `topology.domains`.
