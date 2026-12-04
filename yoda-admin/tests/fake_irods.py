"""A small in-memory iRODS that answers the iCommands zone.py uses, so migrations and
sync steps can be tested for order, idempotency and locking without a server."""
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
        self.log = []           # every mutating command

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
            dst = rest[-1]
            out = "" if (dst, "schema") in self.avus else "Changed schema"
            self.avus[(dst, "schema")] = "1"
            self.log.append(args)
        elif cmd == "iput":
            name = rest[-2].rstrip("/").rsplit("/", 1)[-1]
            self._mkdir(f"{rest[-1]}/{name}")
            self.log.append(args)
        elif cmd == "irsync":
            self.log.append(args)
        else:
            raise AssertionError(f"unexpected command {args}")
        return subprocess.CompletedProcess(args, rc, out, "" if rc == 0 else "not found")

    def _mkdir(self, coll):
        parts = coll.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            self.colls.add("/" + "/".join(parts[:i]))
