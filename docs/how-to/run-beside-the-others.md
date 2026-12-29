# Run it beside the other pieces

`deploy/` runs Dossier on the machine that runs the others. It is a Compose project of its own, so starting it or taking it out
touches none of them.

1. **Update Lattice first,** to a version that has `GET /api/ns/<ns>/match`. With an older one, a name
   that is exactly an identifier in Lattice is still matched, and its facts are copied there, but no other name is, and `away` says "Lattice refused to say what ...
   could be". Then give Dossier a token of its own there (`auth.clients` in Lattice's settings), for the namespaces it reads documents for and no others.
2. **Put the documents in one folder,** with a folder for each site as `deploy/dossier.lake.yaml` names them. Dossier runs as a user of its own,
   so everybody must be able to read them. The container can't write there, so
   a SQLite database [must be a copy](set-a-site-up.md) that isn't in WAL mode.
3. **Fill in the settings and start it:**

    ```bash
    cp deploy/lake.env.example deploy/lake.env && chmod 600 deploy/lake.env
    docker build --build-arg EXTRAS=mcp -t opsos-dossier:latest .
    docker compose -f deploy/docker-compose.lake.yml --env-file deploy/lake.env up -d --no-build
    ```

4. **[Set the sites up](set-a-site-up.md).** Give a made-up site `exercise: true` and a namespace of its own. Dossier refuses a real site
   and an exercise in the same namespace.
5. **Tell Sigint and Conn.** Sigint reads `DOSSIER_URL` and `DOSSIER_TOKEN`. Conn has a neighbor `dossier` with a `url` and a `token`.

## Who gets the token

There is one token, and whoever has it can read and settle everything, for every site. So give it to Sigint, Conn and the person who sets sites up, and
never to a simulator, an onboarding script or an agent that works for a made-up site.

Conn asks Dossier with that token on behalf of whoever Conn lets in, so Conn's own sign-in decides who sees the maps and documents there. Port 8106 is open to the
network that the machine is on, over plain HTTP like the other pieces. Docker's published ports go past a firewall such as ufw on the machine itself.

## Memory and disk

| | Without `scan` | With `scan` |
| --- | --- | --- |
| Image | 0.5 GB | 1.05 GB |
| Memory while it waits | 60 to 100 MB | the same |
| Memory while it reads | about 100 MB for a PDF of 300 pages | 1.4 GB for a scanned A4 page, 2.7 GB for a large sheet |
| `MEMORY` | `1g` | `4g` |
| `memory_mb` | 700 | 3000 |

Reading a file and drawing a page are processes of their own, each with that limit. If both pass the container's limit together, the kernel ends one of them, and Dossier goes on.

A copy of each version of a document that is kept (`keep`) is on the disk too.

## Back it up

Everything it has is in the volume `dossier_dossier-data`: `dossier.db`, and the documents under `files/`. For a copy of the database while Dossier runs, use SQLite's
own backup, because copying the file misses what is still in `dossier.db-wal`:

```bash
docker exec -i dossier-dossier-1 python - <<'EOF'
import sqlite3
new = sqlite3.connect("/var/lib/dossier/copy.db")
sqlite3.connect("/var/lib/dossier/dossier.db").backup(new)
new.close()
EOF
docker cp dossier-dossier-1:/var/lib/dossier/copy.db . && docker exec dossier-dossier-1 rm /var/lib/dossier/copy.db
```

## Update it

Build the new version, then run the same `up -d --no-build`. It starts again with the volume it has, and changes the database itself when it needs to, so make a copy first.

## Take it out

1. Take each site down, and look once more. That takes back what Dossier gave Lattice, so do it before you stop Dossier:

    ```bash
    curl -X DELETE -H "Authorization: Bearer $DOSSIER_TOKEN" "http://localhost:8106/api/setups/northfield?by=<your name>"
    curl -X POST -H "Authorization: Bearer $DOSSIER_TOKEN" http://localhost:8106/api/look
    ```

    `GET /api/info` should then have nothing in `away`.
2. Take its settings out of Sigint and Conn.
3. `docker compose -f deploy/docker-compose.lake.yml --env-file deploy/lake.env down`. The volume stays until you remove it.

What a person settled stays in Lattice: the connections they accepted, and an empty record with the decision for each name they settled.
