"""Bring an iRODS zone to the state a Yoda release expects.

Replaces the 67 imperative tasks of the Ansible role `yoda_rulesets` with:

  * migrations: numbered, run once, recorded as the AVU org_yoda_zone_version on /<zone>
  * sync:       declarative steps that run on every `zone upgrade` (content, config AVUs)

Both use the same tools the Ansible role uses (iCommands as the iRODS service
account and the scripts shipped in the ruleset), so the result is identical.
Every step is idempotent: running `zone upgrade` twice changes nothing the second time.
"""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import config as cfgmod
from . import paths

IRL = "irods_rule_engine_plugin-irods_rule_language-instance"
VERSION_ATTR = "org_yoda_zone_version"
LOCK_ATTR = "org_yoda_zone_lock"
LOCK_STALE_SECS = 1800


class ZoneError(Exception):
    pass


class Ctx:
    def __init__(self, full: Dict[str, Any], dry_run: bool = False, verbose: bool = False):
        self.full = full
        self.zone = full["zone"]["name"]
        self.resc = full["zone"]["default_resource"]
        self.dry_run = dry_run
        self.verbose = verbose
        self.ruleset = paths.RULESET_ROOT
        self.changed: List[str] = []

    @property
    def yoda(self) -> str:
        return f"/{self.zone}/yoda"

    def run(self, args: List[str], check: bool = True, write: bool = True) -> Tuple[int, str, str]:
        if self.dry_run and write:
            print("    would run:", " ".join(args))
            return 0, "", ""
        if self.verbose:
            print("    $", " ".join(args))
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if check and p.returncode != 0:
            raise ZoneError(f"{' '.join(args)} failed ({p.returncode}): {p.stderr.strip() or p.stdout.strip()}")
        return p.returncode, p.stdout, p.stderr

    def exists(self, coll: str) -> bool:
        rc, _o, err = self.run(["ils", coll], check=False, write=False)
        return rc == 0

    def mkcoll(self, coll: str, inherit: bool = True, public_read: bool = True) -> None:
        if self.exists(coll):
            return
        self.run(["imkdir", "-p", coll])
        if inherit:
            self.run(["ichmod", "-rM", "inherit", coll])
        if public_read:
            self.run(["ichmod", "-rM", "read", "public", coll])
        self.changed.append(f"created {coll}")

    def avu_get(self, coll: str, attr: str) -> Optional[str]:
        rc, out, _ = self.run(["imeta", "ls", "-C", coll, attr], check=False, write=False)
        if rc != 0:
            return None
        for line in out.splitlines():
            if line.startswith("value: "):
                return line[len("value: "):]
        return None

    def avu_set(self, coll: str, attr: str, value: str) -> None:
        if self.avu_get(coll, attr) == value:
            return
        self.run(["imeta", "set", "-C", coll, attr, value])
        self.changed.append(f"AVU {attr}={value} on {coll}")


# ---------------------------------------------------------------- migrations (run once)

def m0001_privilege_groups(c: Ctx) -> None:
    """Group-manager privilege groups (tools/group-manager-setup.sh)."""
    _rc, out, _ = c.run(["iadmin", "lg"], write=False)
    if "priv-admin" not in out.split():
        c.run([os.path.join(c.ruleset, "tools", "group-manager-setup.sh")])
        c.changed.append("privilege groups")


def m0002_system_collections(c: Ctx) -> None:
    """System collections /<zone>/yoda and, with revisions, /<zone>/yoda/revisions."""
    rev = 1 if c.full["features"]["revisions"] else 0
    c.run(["irule", "-r", IRL, "-F", os.path.join(c.ruleset, "tools", "create-system-collections.r"),
           f"*enableRevisions={rev}"])


def m0003_yoda_collections(c: Ctx) -> None:
    """Collections the portal and ruleset read: schemas, templates, licenses, publication, flags."""
    for name in ("schemas", "templates", "licenses"):
        c.mkcoll(f"{c.yoda}/{name}")
    for name in ("publication", "flags"):
        c.mkcoll(f"{c.yoda}/{name}", inherit=False, public_read=False)


def m0004_home_access(c: Ctx) -> None:
    """From roles/irods_icat: public and the anonymous user (anonymous DavRODS) may read /<zone>/home,
    and the default /<zone>/home/public collection is removed when it is empty."""
    home = f"/{c.zone}/home"
    _rc, out, _ = c.run(["iadmin", "lu"], write=False)
    if "anonymous#" + c.zone not in out.split():
        c.run(["iadmin", "mkuser", "anonymous", "rodsuser"])
        c.changed.append("user anonymous")
    _rc, acl, _ = c.run(["ils", "-A", home], write=False)
    for who, marker in (("public", f"g:public#{c.zone}:read"), ("anonymous", f"anonymous#{c.zone}:read")):
        if marker not in acl:
            c.run(["ichmod", "-M", "read", who, home])
            c.changed.append(f"read access for {who} on {home}")
    pub = f"{home}/public"
    if c.exists(pub):
        rc, listing, _ = c.run(["ils", pub], check=False, write=False)
        if rc == 0 and len([line for line in listing.splitlines() if line.strip()]) <= 1:
            c.run(["irmdir", pub])
            c.changed.append(f"removed empty {pub}")


# Specific queries iRODS ships that Yoda does not use (roles/irods_icat).
UNUSED_SPECIFIC_QUERIES = [
    "listQueryByAliasLike", "findQueryByAlias", "ilsLACollections", "ilsLADataObjects",
    "listSharedCollectionsOwnedByUser", "listSharedCollectionsSharedWithUser",
    "listUserACLForDataObjViaGroup", "listUserACLForCollectionViaGroup",
]


def m0005_specific_queries(c: Ctx) -> None:
    """Remove the unused specific queries (roles/irods_icat); absent ones are fine."""
    _rc, out, _ = c.run(["iadmin", "lsql"], check=False, write=False)
    for q in UNUSED_SPECIFIC_QUERIES:
        if q in out:
            c.run(["iadmin", "rsq", q], check=False)
            c.changed.append(f"removed specific query {q}")


MIGRATIONS: List[Tuple[int, str, Callable[[Ctx], None]]] = [
    (1, "privilege groups", m0001_privilege_groups),
    (2, "system collections", m0002_system_collections),
    (3, "yoda collections", m0003_yoda_collections),
    (4, "home access and anonymous user", m0004_home_access),
    (5, "unused specific queries", m0005_specific_queries),
]
LATEST = MIGRATIONS[-1][0]


# ---------------------------------------------------------------- sync (every run)

def shipped_schemas(c: Ctx) -> List[str]:
    d = os.path.join(c.ruleset, "schemas")
    return sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))) if os.path.isdir(d) else []


SCHEMA_FILES = ("metadata.json", "uischema.json")   # what tools/update-schema.py syncs
SELECTABLE_ATTR = "org_schema_user_selectable"


def iquest_rows(c: Ctx, select: str, ncols: int) -> Optional[List[List[str]]]:
    """Rows of a general query, or None when the query failed (the caller then checks one by one)."""
    fmt = "\t".join(["%s"] * ncols)
    rc, out, err = c.run(["iquest", "--no-page", fmt, select], check=False, write=False)
    if "CAT_NO_ROWS_FOUND" in out + err:
        return []
    if rc != 0:
        return None
    rows = [line.split("\t") for line in out.splitlines() if line.strip()]
    return rows if all(len(r) == ncols for r in rows) else None


def _local_checksums(path: str) -> Tuple[str, str]:
    """The iRODS sha2 and md5 checksum forms of a local file."""
    sha, md5 = hashlib.sha256(), hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            sha.update(chunk)
            md5.update(chunk)
    return "sha2:" + base64.b64encode(sha.digest()).decode("ascii"), md5.hexdigest()


class SchemaState:
    """What is in /<zone>/yoda/schemas, read with three queries instead of ~10 iCommands per schema.

    Every connection costs an iRODS agent (about 0.4 s), so on a converged zone the per-schema
    checks of tools/update-schema.py dominated `zone upgrade`. When a query fails, `known` is
    False and every schema goes the slow way, which is always correct."""

    def __init__(self, c: Ctx):
        base = f"{c.yoda}/schemas"
        like = f"COLL_NAME like '{base}/%'"
        colls = iquest_rows(c, f"SELECT COLL_NAME WHERE {like}", 1)
        objs = iquest_rows(c, f"SELECT COLL_NAME, DATA_NAME, DATA_CHECKSUM WHERE {like}", 3)
        avus = iquest_rows(c, f"SELECT COLL_NAME, META_COLL_ATTR_VALUE WHERE {like} "
                              f"AND META_COLL_ATTR_NAME = '{SELECTABLE_ATTR}'", 2)
        self.known = None not in (colls, objs, avus)
        self.colls = {r[0] for r in colls or []}
        self.checksums: Dict[str, set] = {}   # every replica's checksum, per data object
        for coll, name, chk in objs or []:
            self.checksums.setdefault(f"{coll}/{name}", set()).add(chk.strip())
        self.selectable: Dict[str, str] = {}
        for coll, value in avus or []:
            self.selectable[coll] = value

    def in_sync(self, src: str, dst: str) -> bool:
        """Every file update-schema.py would sync exists in iRODS, with this content on all replicas."""
        if not self.known or dst not in self.colls:
            return False
        for name in SCHEMA_FILES:
            local = os.path.join(src, name)
            have = self.checksums.get(f"{dst}/{name}")
            if not os.path.isfile(local) or not have:
                return False
            if not have <= set(_local_checksums(local)):
                return False
        return True


def _sync_schema(c: Ctx, st: SchemaState, tool: str, src: str, dst: str, what: str, selectable: str) -> None:
    if not st.in_sync(src, dst):
        c.mkcoll(dst)
        _rc, out, _ = c.run(["python3", tool, "--default-resource", c.resc, src, dst])
        if "Changed" in out or (c.dry_run and st.known):   # a dry run cannot ask the tool
            c.changed.append(what)
    if st.known and st.selectable.get(dst) == selectable:
        return
    c.avu_set(dst, SELECTABLE_ATTR, selectable)


def s_schemas(c: Ctx) -> None:
    wanted = c.full["content"]["schemas"] or {n: {"active": True} for n in shipped_schemas(c)}
    tool = os.path.join(c.ruleset, "tools", "update-schema.py")
    st = SchemaState(c)
    for name, opts in sorted(wanted.items()):
        src = os.path.join(c.ruleset, "schemas", name)
        if not os.path.isdir(src):
            raise ZoneError(f"content.schemas.{name}: not shipped by the installed ruleset")
        _sync_schema(c, st, tool, src, f"{c.yoda}/schemas/{name}", f"schema {name}",
                     "True" if (opts or {}).get("active", True) else "False")
    default = c.full["content"]["default_schema"]
    _sync_schema(c, st, tool, os.path.join(c.ruleset, "schemas", default), f"{c.yoda}/schemas/default",
                 "default schema", "True")


def s_put_once(c: Ctx, name: str, owner_group: Optional[str] = None) -> None:
    """terms and file_formats: installed when absent, then owned by the functional admins."""
    dst = f"{c.yoda}/{name}"
    if not c.exists(dst):
        c.run(["iput", "-R", c.resc, "-r", os.path.join(c.ruleset, name), c.yoda])
        c.run(["ichmod", "-rM", "inherit", dst])
        c.run(["ichmod", "-rM", "read", "public", dst])
        c.changed.append(f"installed {name}")
    if owner_group:
        if not c.exists(dst):  # only in a dry run: the iput above was not executed
            c.run(["ichmod", "-rM", "own", owner_group, dst])
            return
        _rc, out, _ = c.run(["ils", "-A", dst], write=False)
        if f"g:{owner_group}#{c.zone}:own" not in out:
            c.run(["ichmod", "-rM", "own", owner_group, dst])


def s_rsync(c: Ctx, name: str) -> None:
    rc, out, _ = c.run(["irsync", "-Kr", "-R", c.resc, os.path.join(c.ruleset, name) + "/",
                        f"i:{c.yoda}/{name}/"], check=False)
    if rc not in (0, 1):
        raise ZoneError(f"irsync of {name} failed")


def s_config_avus(c: Ctx) -> None:
    """Instance settings the ruleset reads from AVUs on /<zone>/yoda."""
    u, i = c.full["urls"], c.full["instance"]
    avus = {
        "org_yoda_instance": i["name"],
        "org_yoda_prefix": i["prefix"],
        "org_random_id_length": str(i["random_id_length"]),
        "org_public_vhost": u["public"],
        "org_public_host": c.full["publication"]["public_host"],   # SSH target of securecopy.sh
        "org_moai_host": u["public"],
        "org_davrods_vhost": u["davrods"],
    }
    if i["datacite_prefix"]:
        avus["org_datacite_prefix"] = i["datacite_prefix"]
    if u.get("davrods_anonymous"):
        avus["org_davrods_anonymous_vhost"] = u["davrods_anonymous"]
    if c.full["publication"]["verbose"]:
        avus["org_publication_verbose_mode"] = "Yes"
    for k, v in avus.items():
        c.avu_set(c.yoda, k, v)
    # The ruleset tests for the presence of this one, so turning it off removes it.
    old = c.avu_get(c.yoda, "org_publication_verbose_mode")
    if old is not None and "org_publication_verbose_mode" not in avus:
        c.run(["imeta", "rm", "-C", c.yoda, "org_publication_verbose_mode", old])
        c.changed.append("removed AVU org_publication_verbose_mode")


def s_datarequest(c: Ctx) -> None:
    if not c.full["features"]["datarequest"]:
        return
    if not c.exists(f"{c.yoda}/datarequest"):
        c.run(["imkdir", f"{c.yoda}/datarequest"])
        c.run(["ichmod", "read", "public", f"{c.yoda}/datarequest"])
    if not c.exists(f"{c.yoda}/datarequest/schemas"):
        c.run([os.path.join(c.ruleset, "tools", "install-datarequest-schemas.sh"), c.zone])
    if not c.exists(f"/{c.zone}/home/datarequests-research"):
        c.run([os.path.join(c.ruleset, "tools", "create-data-directory.sh")])


def s_grid_config(c: Ctx) -> None:
    """With PAM, the minimum lifetime of generated iRODS passwords (DavRODS sessions rely on it)."""
    if c.full["zone"]["auth_scheme"] != "pam_password":
        return
    want = str(c.full["zone"]["pam_password_min_time"])
    _rc, out, _ = c.run(["iadmin", "get_grid_configuration", "authentication", "password_min_time"],
                        check=False, write=False)
    if out.strip() != want:
        c.run(["iadmin", "set_grid_configuration", "authentication", "password_min_time", want])
        c.changed.append(f"grid configuration authentication.password_min_time={want}")


# The schema of tools/setup_tokens.sh, created with the ruleset's vendored sqlcipher3 so the
# provider needs no sqlcipher command line tool (EPEL on EL9).
_TOKEN_SCHEMA = ("CREATE TABLE IF NOT EXISTS tokens (user TEXT NOT NULL, label TEXT NOT NULL, token TEXT NOT NULL, "
                 "gen_time INTEGER, exp_time INTEGER, UNIQUE (user, label) ON CONFLICT ABORT)")
_TOKEN_SCRIPT = """
import sys
sys.path.insert(0, sys.argv[2])
from sqlcipher3 import dbapi2 as sqlite3
pw = sys.stdin.readline().rstrip("\\n")
conn = sqlite3.connect(sys.argv[1])
conn.execute("PRAGMA key='" + pw.replace("'", "''") + "'")
conn.execute(sys.argv[3])
conn.commit()
conn.close()
"""


def _create_token_db(db: str, pw: str) -> None:
    os.makedirs(os.path.dirname(db), exist_ok=True)
    site = paths.p("/usr/lib/yoda/ruleset/site-packages")
    p = subprocess.run([sys.executable, "-c", _TOKEN_SCRIPT, db, site, _TOKEN_SCHEMA], input=pw + "\n",
                       text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise ZoneError(f"creating the token database failed: {p.stderr.strip()[-500:]}")
    os.chmod(db, 0o600)


def s_token_database(c: Ctx) -> None:
    """The data access token database (tools/setup_tokens.sh), created once when tokens are enabled."""
    if not c.full["features"]["tokens"]:
        return
    db = os.path.join(paths.RULESET_VAR, "accesstokens.db")
    if os.path.exists(db):
        return
    from . import secrets
    pw = secrets.read("token_database_password")
    if pw is None:
        raise ZoneError("features.tokens is on but the secret token_database_password is missing")
    if c.dry_run:
        print("    would create the token database", db)
        return
    _create_token_db(db, pw)
    c.changed.append("token database")


# Yoda's catalog indexes (upstream role yoda_database_indexes): trigram GIN indexes that the
# portal's search and browse queries (UPPER(...) LIKE '%...%') use.
CATALOG_INDEXES = {
    "idx_yoda_coll1": ("r_coll_main", "coll_name"),
    "idx_yoda_coll2": ("r_coll_main", "parent_coll_name"),
    "idx_yoda_data1": ("r_data_main", "data_name"),
    "idx_yoda_meta1": ("r_meta_main", "meta_attr_value"),
    "idx_yoda_meta2": ("r_meta_main", "meta_attr_unit"),
}


def _catalog_password() -> Optional[str]:
    """The catalog password: the secret (root, containers), else the copy iRODS itself reads in
    server_config.json (zone upgrade runs as the iRODS service account, the secret is root's)."""
    from . import secrets
    try:
        pw = secrets.read("icat_db_password")
    except OSError:      # present but root's (0600): the usual case as the service account
        pw = None
    if pw:
        return pw
    try:
        import json
        with open(paths.p("/etc/irods/server_config.json")) as fh:
            return json.load(fh)["plugin_configuration"]["database"]["password"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _catalog_sql(c: Ctx, sql: str, write: bool = True) -> str:
    """Run one statement on the catalog as its owner (yoda.yml database section)."""
    if c.dry_run and write:
        print("    would run SQL:", sql)
        return ""
    db = c.full["database"]
    pw = _catalog_password()
    if pw is None:
        raise ZoneError("catalog indexes: no catalog password (secret icat_db_password or "
                        "/etc/irods/server_config.json); set database.yoda_indexes: false to skip them")
    p = subprocess.run(["psql", "-X", "-h", str(db["host"]), "-p", str(db["port"]), "-U", db["user"],
                        "-d", db["name"], "-v", "ON_ERROR_STOP=1", "-tAc", sql],
                       env=dict(os.environ, PGPASSWORD=pw, PGCONNECT_TIMEOUT="10"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        raise ZoneError(f"catalog indexes: {sql.split('(')[0].strip()} failed: {p.stderr.strip()}")
    return p.stdout


def s_catalog_indexes(c: Ctx) -> None:
    """Yoda's trigram indexes on the catalog (database.yoda_indexes). Built CONCURRENTLY, so a
    large catalog stays writable meanwhile; a build that was interrupted leaves an invalid index,
    which is dropped and built again."""
    want = c.full["database"]["yoda_indexes"]
    names = ", ".join(f"'{n}'" for n in CATALOG_INDEXES)
    rows = _catalog_sql(c, "SELECT c.relname, i.indisvalid FROM pg_class c JOIN pg_index i "
                           f"ON i.indexrelid = c.oid WHERE c.relname IN ({names})", write=False)
    have = dict(r.split("|", 1) for r in rows.split() if "|" in r)
    if not want:
        for name in sorted(set(have) & set(CATALOG_INDEXES)):
            _catalog_sql(c, f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            c.changed.append(f"dropped catalog index {name}")
        return
    ext = _catalog_sql(c, "SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'", write=False).strip()
    if ext != "1":
        try:
            # pg_trgm is a trusted extension (PostgreSQL 13+): the database owner may create it.
            _catalog_sql(c, "CREATE EXTENSION IF NOT EXISTS pg_trgm")
        except ZoneError as e:
            hint = ("Install the PostgreSQL contrib package on the database host (EL: postgresql-contrib)"
                    if "control file" in str(e) else
                    "The catalog role may not create it: have a database superuser run "
                    f"CREATE EXTENSION pg_trgm; in database {c.full['database']['name']}")
            raise ZoneError(f"{e}\n  {hint}, or set database.yoda_indexes: false.") from None
        c.changed.append("catalog extension pg_trgm")
    for name, (table, column) in CATALOG_INDEXES.items():
        if have.get(name) == "t":
            continue
        if name in have:
            _catalog_sql(c, f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
        _catalog_sql(c, f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} "
                        f"USING gin (UPPER({column}) gin_trgm_ops)")
        c.changed.append(f"catalog index {name}")


SYNC: List[Tuple[str, Callable[[Ctx], None]]] = [
    ("metadata schemas", s_schemas),
    ("terms", lambda c: s_put_once(c, "terms")),
    ("templates", lambda c: s_rsync(c, "templates")),
    ("licenses", lambda c: s_rsync(c, "licenses")),
    ("file formats", lambda c: s_put_once(c, "file_formats", owner_group="priv-admin")),
    ("instance AVUs", s_config_avus),
    ("datarequest module", s_datarequest),
    ("grid configuration", s_grid_config),
    ("token database", s_token_database),
    ("catalog indexes", s_catalog_indexes),
]


# ---------------------------------------------------------------- driver

def current_version(c: Ctx) -> int:
    v = c.avu_get(f"/{c.zone}", VERSION_ATTR)
    return int(v) if v and v.isdigit() else 0


def _lock(c: Ctx) -> str:
    me = f"{socket.gethostname()}:{os.getpid()}:{int(time.time())}"
    held = c.avu_get(f"/{c.zone}", LOCK_ATTR)
    if held:
        try:
            age = time.time() - int(held.rsplit(":", 1)[1])
        except (ValueError, IndexError):
            age = LOCK_STALE_SECS + 1
        if age < LOCK_STALE_SECS:
            raise ZoneError(f"zone upgrade already running ({held}); retry later or remove the AVU {LOCK_ATTR}")
    c.run(["imeta", "set", "-C", f"/{c.zone}", LOCK_ATTR, me])
    if c.avu_get(f"/{c.zone}", LOCK_ATTR) != me and not c.dry_run:
        raise ZoneError("lost the race for the zone upgrade lock")
    return me


def _unlock(c: Ctx) -> None:
    c.run(["imeta", "rm", "-C", f"/{c.zone}", LOCK_ATTR, c.avu_get(f"/{c.zone}", LOCK_ATTR) or ""], check=False)


def status(full: Dict[str, Any]) -> Dict[str, Any]:
    c = Ctx(full)
    v = current_version(c)
    return {"zone": c.zone, "version": v, "latest": LATEST,
            "pending": [f"{n:04d} {t}" for n, t, _ in MIGRATIONS if n > v]}


def upgrade(full: Dict[str, Any], dry_run: bool = False, verbose: bool = False) -> Ctx:
    c = Ctx(full, dry_run=dry_run, verbose=verbose)
    _lock(c)
    try:
        v = current_version(c)
        for n, title, fn in MIGRATIONS:
            if n <= v:
                continue
            print(f"  migration {n:04d}: {title}")
            fn(c)
            if not dry_run:
                c.run(["imeta", "set", "-C", f"/{c.zone}", VERSION_ATTR, str(n)])
        for title, fn in SYNC:
            print(f"  sync: {title}")
            fn(c)
    finally:
        if not dry_run:
            _unlock(c)
    return c


def wait_for_irods(timeout: int = 300) -> None:
    deadline = time.time() + timeout
    while True:
        p = subprocess.run(["ils", "/"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if p.returncode == 0:
            return
        if time.time() > deadline:
            raise ZoneError("iRODS did not answer `ils /` in time; is the service account authenticated (iinit)?")
        time.sleep(2)


def load_full() -> Dict[str, Any]:
    return cfgmod.with_defaults(cfgmod.load(paths.ETC))
