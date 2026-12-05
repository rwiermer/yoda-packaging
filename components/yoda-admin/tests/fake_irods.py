"""A small in-memory iRODS that answers the iCommands zone.py uses, so migrations and
sync steps can be tested for order, idempotency and locking without a server."""
import base64
import hashlib
import os
import re
import subprocess

REAL_RUN = subprocess.run  # captured before any test patches it


class FakeIrods:
    def __init__(self, zone="tempZone"):
        self.zone = zone
        self.colls = {"/", f"/{zone}", f"/{zone}/home", f"/{zone}/home/public"}
        self.avus = {}          # (coll, attr) -> value
        self.groups = {"public", "rodsadmin"}
        self.acls = set()       # (coll, perm, who)
        self.users = {"rods"}
        self.grid = {}
        self.sq = {"listQueryByAliasLike", "ilsLACollections", "keepThisOne"}
        self.objs = {}          # data object path -> [checksum of each replica]
        self.queries = 0        # iquest calls
        self.iquest_fails = False
        self.log = []           # every mutating command
        self.pg_ext = set()     # catalog extensions
        self.pg_idx = {}        # catalog index name -> valid ("t"/"f")
        self.pg_env = None      # environment of the last psql call
        self.pg_ext_denied = False

    def __call__(self, args, stdout=None, stderr=None, text=None, **kw):
        cmd, rest = args[0].rsplit("/", 1)[-1], args[1:]
        rc, out = 0, ""
        if cmd == "ils":
            coll = rest[-1]
            rc = 0 if coll in self.colls else 4
            if "-A" in rest:
                out = "\n".join((f"g:{w}" if w in self.groups else w) + f"#{self.zone}:{p}"
                                 for c, p, w in self.acls if c == coll)
            elif rc == 0:
                out = coll + ":\n" + "\n".join("  C- " + x for x in sorted(self.colls)
                                                if x.startswith(coll + "/") and x.count("/") == coll.count("/") + 1)
        elif cmd == "imkdir":
            self._mkdir(rest[-1])
            self.log.append(args)
        elif cmd == "ichmod":
            perm, who, coll = (rest[1], rest[2], rest[3]) if rest[0].startswith("-") and len(rest) == 4 else \
                ((rest[1], "", rest[2]) if rest[0].startswith("-") else (rest[0], rest[1], rest[2]))
            self.acls.add((coll, perm, who))
            self.log.append(args)
        elif cmd == "imeta":
            op, coll, attr = rest[0], rest[2], rest[3]
            if op == "ls":
                v = self.avus.get((coll, attr))
                out = f"AVUs defined for collection {coll}:\n" + (f"attribute: {attr}\nvalue: {v}\nunits:\n" if v else "None\n")
            elif op == "set":
                self.avus[(coll, attr)] = rest[4]
                self.log.append(args)
            elif op == "rm":
                self.avus.pop((coll, attr), None)
                self.log.append(args)
        elif cmd == "iadmin" and rest[0] == "lg":
            out = "\n".join(sorted(self.groups))
        elif cmd == "iadmin" and rest[0] == "lu":
            out = "\n".join(f"{u}#{self.zone}" for u in sorted(self.users))
        elif cmd == "iadmin" and rest[0] == "mkuser":
            self.users.add(rest[1])
            self.log.append(args)
        elif cmd == "iadmin" and rest[0] == "lsql":
            out = "\n".join(f"{q}\nSELECT ...\n----" for q in sorted(self.sq))
        elif cmd == "iadmin" and rest[0] == "rsq":
            self.sq.discard(rest[1])
            self.log.append(args)
        elif cmd == "iadmin" and rest[0] == "get_grid_configuration":
            out = self.grid.get((rest[1], rest[2]), "1")
        elif cmd == "iadmin" and rest[0] == "set_grid_configuration":
            self.grid[(rest[1], rest[2])] = rest[3]
            self.log.append(args)
        elif cmd == "irmdir":
            self.colls.discard(rest[-1])
            self.log.append(args)
        elif cmd == "group-manager-setup.sh":
            self.groups |= {"priv-admin", "priv-group-add", "priv-category-add"}
            self.log.append(args)
        elif cmd == "irule":
            self._mkdir(f"/{self.zone}/yoda")
            if "*enableRevisions=1" in args:
                self._mkdir(f"/{self.zone}/yoda/revisions")
            self.log.append(args)
        elif cmd in ("python3",) and rest[0].endswith("update-schema.py"):
            src, dst = rest[-2], rest[-1]
            self._mkdir(dst)
            changed = False
            for name in ("metadata.json", "uischema.json"):
                with open(os.path.join(src, name), "rb") as fh:
                    want = "sha2:" + base64.b64encode(hashlib.sha256(fh.read()).digest()).decode()
                if self.objs.get(f"{dst}/{name}") != [want]:
                    self.objs[f"{dst}/{name}"] = [want]
                    changed = True
            out = "Changed" if changed else ""
            self.log.append(args)
        elif cmd == "psql":
            self.pg_env = kw.get("env")
            rc, out = self._psql(rest[rest.index("-tAc") + 1])
            if rc:
                return subprocess.CompletedProcess(args, rc, "", "ERROR: permission denied to create extension")
        elif cmd == "iquest":
            self.queries += 1
            rc, out = self._iquest(rest[-1])
        elif cmd == "iput":
            name = rest[-2].rstrip("/").rsplit("/", 1)[-1]
            self._mkdir(f"{rest[-1]}/{name}")
            self.log.append(args)
        elif cmd == "irsync":
            self.log.append(args)
        else:
            raise AssertionError(f"unexpected command {args}")
        return subprocess.CompletedProcess(args, rc, out, "" if rc == 0 else "not found")

    def _psql(self, sql):
        m = re.match(r"(CREATE INDEX CONCURRENTLY IF NOT EXISTS|DROP INDEX CONCURRENTLY IF EXISTS) (\w+)", sql)
        if sql.startswith("SELECT c.relname"):
            return 0, "\n".join(f"{n}|{v}" for n, v in sorted(self.pg_idx.items()))
        if sql.startswith("SELECT 1 FROM pg_extension"):
            return 0, "1" if "pg_trgm" in self.pg_ext else ""
        if sql.startswith("CREATE EXTENSION"):
            if self.pg_ext_denied:
                return 3, ""
            self.pg_ext.add("pg_trgm")
        elif m and m.group(1).startswith("CREATE"):
            assert "pg_trgm" in self.pg_ext and "gin_trgm_ops" in sql
            self.pg_idx[m.group(2)] = "t"
        elif m:
            self.pg_idx.pop(m.group(2), None)
        else:
            raise AssertionError(f"unexpected SQL {sql}")
        self.log.append(["psql", sql])
        return 0, ""

    def _iquest(self, q):
        """The three queries of zone.SchemaState: collections, data objects, one collection AVU."""
        if self.iquest_fails:
            return 4, ""
        m = re.search(r"COLL_NAME like '([^']*)%'", q)
        prefix = m.group(1)
        if q.startswith("SELECT COLL_NAME WHERE"):
            rows = [[c] for c in sorted(self.colls) if c.startswith(prefix)]
        elif "DATA_CHECKSUM" in q:
            rows = [[p.rsplit("/", 1)[0], p.rsplit("/", 1)[1], chk]
                    for p, chks in sorted(self.objs.items()) if p.startswith(prefix) for chk in chks]
        else:
            attr = re.search(r"META_COLL_ATTR_NAME = '([^']*)'", q).group(1)
            rows = [[c, v] for (c, a), v in sorted(self.avus.items()) if a == attr and c.startswith(prefix)]
        if not rows:
            return 1, "CAT_NO_ROWS_FOUND: Nothing was found matching your query"
        return 0, "\n".join("\t".join(r) for r in rows) + "\n"

    def _mkdir(self, coll):
        parts = coll.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            self.colls.add("/" + "/".join(parts[:i]))
