"""iRODS plugins: the catalog, the `irods.plugins` section of yoda.yml, and the parts of
server_config.json that follow from them.

Two inputs:
  - the plugin catalog: /usr/share/yoda/admin/plugins/*.yml (shipped with yoda-admin, pinned to
    the iRODS release of this Yoda release) and /etc/yoda/plugins/*.yml (the site's own entries,
    for plugins it builds or packages itself). A site entry with the same name wins.
  - `irods.plugins` in yoda.yml: which plugins are enabled, and their configuration.

yoda-admin owns these parts of server_config.json, on VMs and in containers alike:
  plugin_configuration.rule_engines (the whole array, Yoda's own engines included),
  rule_engine_namespaces, and plugin_configuration.{authentication,network,resource}.
A hand edit there is drift: `config render --check` reports it, `config render` puts it back.
"""
from __future__ import annotations

import copy
import glob
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from typing import Any, Dict, List, Optional

import yaml

from . import paths

# --- Yoda's own rule engines (as roles/irods_icat/templates/setup_irods_provider.json.j2) --------

IRL = "irods_rule_engine_plugin-irods_rule_language"
PY = "irods_rule_engine_plugin-python"
CPP = "irods_rule_engine_plugin-cpp_default_policy"


def yoda_engines() -> Dict[str, Dict[str, Any]]:
    return {
        "irl": {"instance_name": IRL + "-instance",
                "plugin_name": IRL,
                "plugin_specific_configuration": {
                    "re_data_variable_mapping_set": ["core"],
                    "re_function_name_mapping_set": ["core"],
                    # rules-uu: the Yoda ruleset's compiled rule base (yoda-ruleset).
                    "re_rulebase_set": ["rules-uu", "core"],
                    "regexes_for_supported_peps": ["ac[^ ]*", "msi[^ ]*",
                                                   "[^ ]*pep_[^ ]*_(pre|post|except|finally)"]},
                "shared_memory_instance": "irods_rule_language_rule_engine"},
        "python": {"instance_name": PY + "-instance", "plugin_name": PY, "plugin_specific_configuration": {}},
        "cpp": {"instance_name": CPP + "-instance", "plugin_name": CPP, "plugin_specific_configuration": {}},
    }


BUILTIN_PLUGINS = {IRL, PY, CPP}
POSITIONS = ("first", "before_python", "last")
PLUGIN_TYPES = ("authentication", "network", "resource")
KINDS = ("rule_engine", "microservice", "resource", "authentication", "network", "api")
# Where the iRODS packages put plugins: Debian and Ubuntu, EL.
PLUGIN_DIRS = ("/usr/lib/irods/plugins", "/usr/lib64/irods/plugins")
# Keys of a plugin entry in yoda.yml.
ENTRY_KEYS = {"enabled", "version", "rule_engine", "rule_engine_namespaces", "plugin_configuration"}
# Keys whose literal value looks like a secret: they must be {secret: name}.
SECRET_LIKE = re.compile(r"(^|_)(password|passwd|secret|token|key)$")
SECRET_NAME = re.compile(r"^[a-z0-9_]+$")


class PluginError(Exception):
    pass


# --- catalog ---------------------------------------------------------------------------------------

def catalog_dirs() -> List[str]:
    return [paths.p("/usr/share/yoda/admin/plugins"), os.path.join(paths.ETC, "plugins")]


def catalog() -> Dict[str, Dict[str, Any]]:
    """name -> catalog entry, with `_source` (the file it came from)."""
    out: Dict[str, Dict[str, Any]] = {}
    for d in catalog_dirs():
        for f in sorted(glob.glob(os.path.join(d, "*.yml"))):
            with open(f) as fh:
                e = yaml.safe_load(fh) or {}
            if not isinstance(e, dict) or "name" not in e:
                raise PluginError(f"{f}: a catalog entry is a mapping with a name")
            e["_source"] = f
            out[e["name"]] = e
    return out


def catalog_errors(cat: Dict[str, Dict[str, Any]]) -> List[str]:
    """Structural checks of catalog entries (the repository's CI runs them on components/plugins/)."""
    errs = []
    for name, e in cat.items():
        where = e.get("_source", name)
        if e.get("kind") not in KINDS:
            errs.append(f"{where}: kind must be one of {', '.join(KINDS)}")
        has_pkg, has_files = "package" in e, "files" in e
        if has_pkg == has_files and not e.get("local"):
            errs.append(f"{where}: give either package (iRODS repository) or files (URL and sha256), or local: true")
        if has_pkg and not all(k in e for k in ("version", "irods_version")):
            errs.append(f"{where}: a package needs version and irods_version")
        for kind, f in (e.get("files") or {}).items():
            if kind not in ("deb", "rpm") or not isinstance(f, dict) or not {"url", "sha256"} <= set(f):
                errs.append(f"{where}: files.{kind} needs url and sha256 (deb or rpm)")
        d = e.get("defaults") or {}
        if not isinstance(d, dict) or set(d) - (ENTRY_KEYS - {"enabled", "version"}):
            errs.append(f"{where}: defaults may hold rule_engine, rule_engine_namespaces, plugin_configuration")
        for s, spec in (e.get("secrets") or {}).items():
            if not SECRET_NAME.match(s) or not isinstance(spec, dict):
                errs.append(f"{where}: secret {s}: lower-case name and a mapping (description, generated)")
    return errs


# --- yoda.yml --------------------------------------------------------------------------------------

def _merge(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        out = copy.deepcopy(base)
        for k, v in over.items():
            out[k] = _merge(out.get(k), v) if k in out else copy.deepcopy(v)
        return out
    return copy.deepcopy(over)


def enabled(full: Dict[str, Any], cat: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The enabled plugins in yoda.yml order, each with the catalog defaults merged under the
    site's settings: {name, catalog (entry or None), rule_engine, rule_engine_namespaces,
    plugin_configuration, version}."""
    cat = catalog() if cat is None else cat
    out = []
    for name, given in ((full.get("irods") or {}).get("plugins") or {}).items():
        given = given or {}
        if given.get("enabled", True) is False:
            continue
        entry = cat.get(name)
        merged = _merge((entry or {}).get("defaults") or {}, {k: v for k, v in given.items() if k in ENTRY_KEYS})
        out.append({"name": name, "catalog": entry,
                    "rule_engine": merged.get("rule_engine"),
                    "rule_engine_namespaces": merged.get("rule_engine_namespaces") or [],
                    "plugin_configuration": merged.get("plugin_configuration") or {},
                    "version": given.get("version") or (entry or {}).get("version")})
    return out


def _secret_refs(obj: Any, path: str, out: List[tuple]) -> None:
    if isinstance(obj, dict):
        if set(obj) == {"secret"}:
            out.append((path, obj["secret"]))
            return
        for k, v in obj.items():
            _secret_refs(v, f"{path}.{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _secret_refs(v, f"{path}[{i}]", out)


def _plain_secrets(obj: Any, path: str, out: List[str]) -> None:
    if isinstance(obj, dict):
        if set(obj) == {"secret"}:
            return
        for k, v in obj.items():
            if isinstance(v, str) and v and SECRET_LIKE.search(str(k).lower()):
                out.append(f"{path}.{k}")
            else:
                _plain_secrets(v, f"{path}.{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _plain_secrets(v, f"{path}[{i}]", out)


def validate(raw_irods: Any) -> List[str]:
    """Errors in the `irods` section of the raw (merged) configuration."""
    errs: List[str] = []
    if raw_irods is None:
        return errs
    plugins_ = raw_irods.get("plugins") or {}
    if not isinstance(plugins_, dict):
        return ["irods.plugins: must be a mapping of plugin name to its settings"]
    try:
        cat = catalog()
    except (PluginError, yaml.YAMLError) as e:
        return [f"plugin catalog: {e}"]
    for name, given in plugins_.items():
        where = f"irods.plugins.{name}"
        given = {} if given is None else given
        if not isinstance(given, dict):
            errs.append(f"{where}: must be a mapping (or empty)")
            continue
        for k in given:
            if k not in ENTRY_KEYS:
                errs.append(f"{where}.{k}: unknown key (known: {', '.join(sorted(ENTRY_KEYS))})")
        if "enabled" in given and not isinstance(given["enabled"], bool):
            errs.append(f"{where}.enabled: expected boolean")
        for k, t in (("rule_engine", dict), ("rule_engine_namespaces", list), ("plugin_configuration", dict)):
            if k in given and not isinstance(given[k], t):
                errs.append(f"{where}.{k}: expected {t.__name__}")
        if name not in cat and not given.get("rule_engine") and not given.get("plugin_configuration"):
            errs.append(f"{where}: not in the plugin catalog (yoda-admin plugins list); describe it with "
                        "rule_engine or plugin_configuration, or add a catalog entry in /etc/yoda/plugins")
        bad = []
        _plain_secrets(given, where, bad)
        for b in bad:
            errs.append(f"{b}: put secrets in the secrets directory and write {{secret: <name>}} here")
        refs: List[tuple] = []
        _secret_refs(given, where, refs)
        for p, s in refs:
            if not isinstance(s, str) or not SECRET_NAME.match(s):
                errs.append(f"{p}: secret names are lower-case letters, digits and _")
    if errs:
        return errs
    full = {"irods": raw_irods}
    seen: Dict[str, str] = {}
    for p in enabled(full, cat):
        where = f"irods.plugins.{p['name']}"
        if p["catalog"] is not None and p["catalog"].get("available") is False:
            errs.append(f"{where}: no build for the iRODS release of this Yoda release yet "
                        f"({p['catalog'].get('unavailable_reason', 'see the catalog entry')})")
        for ns in p["rule_engine_namespaces"]:
            if not isinstance(ns, str):
                errs.append(f"{where}.rule_engine_namespaces: strings only")
        re_ = p["rule_engine"]
        if re_:
            for k in ("instance_name", "plugin_name"):
                if not isinstance(re_.get(k), str) or not re_.get(k):
                    errs.append(f"{where}.rule_engine.{k}: required")
            if re_.get("position", "last") not in POSITIONS:
                errs.append(f"{where}.rule_engine.position: one of {', '.join(POSITIONS)}")
            if re_.get("plugin_name") in BUILTIN_PLUGINS:
                errs.append(f"{where}.rule_engine: {re_['plugin_name']} is configured by Yoda itself")
            inst = re_.get("instance_name")
            if inst in seen:
                errs.append(f"{where}.rule_engine.instance_name: {inst} is also used by {seen[inst]}")
            seen[inst] = where
        for t in p["plugin_configuration"]:
            if t not in PLUGIN_TYPES:
                errs.append(f"{where}.plugin_configuration.{t}: one of {', '.join(PLUGIN_TYPES)}")
    return errs


def secret_names(full: Dict[str, Any]) -> List[str]:
    """Secrets the enabled plugins refer to."""
    refs: List[tuple] = []
    for p in enabled(full):
        _secret_refs({k: p[k] for k in ("rule_engine", "plugin_configuration")}, p["name"], refs)
    return sorted({s for _p, s in refs})


def catalog_secrets(cat: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, tuple]:
    """name -> (description, generated) of the secrets catalog entries declare."""
    cat = catalog() if cat is None else cat
    out = {}
    for e in cat.values():
        for s, spec in (e.get("secrets") or {}).items():
            out[s] = (spec.get("description", f"secret of the {e['name']} plugin"), bool(spec.get("generated")))
    return out


# --- server_config.json ----------------------------------------------------------------------------

def _resolve(obj: Any, read_secret) -> Any:
    if isinstance(obj, dict):
        if set(obj) == {"secret"}:
            v = read_secret(obj["secret"])
            if v is None:
                raise PluginError(f"missing secret {obj['secret']} (set it with: yoda-admin secrets set {obj['secret']})")
            return v
        return {k: _resolve(v, read_secret) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve(v, read_secret) for v in obj]
    return obj


def _stanza(re_: Dict[str, Any], read_secret) -> Dict[str, Any]:
    s = {k: v for k, v in re_.items() if k != "position"}
    s.setdefault("plugin_specific_configuration", {})
    return _resolve(s, read_secret)


def server_parts(full: Dict[str, Any], read_secret=None) -> Dict[str, Any]:
    """What yoda-admin owns in server_config.json: {rule_engines, rule_engine_namespaces,
    plugin_configuration: {authentication, network, resource}}."""
    if read_secret is None:
        from . import secrets
        read_secret = secrets.read
    y = yoda_engines()
    groups: Dict[str, List[Dict[str, Any]]] = {pos: [] for pos in POSITIONS}
    namespaces = [""]
    pc: Dict[str, Any] = {t: {} for t in PLUGIN_TYPES}
    for p in enabled(full):
        if p["rule_engine"]:
            groups[p["rule_engine"].get("position", "last")].append(_stanza(p["rule_engine"], read_secret))
        for ns in p["rule_engine_namespaces"]:
            if ns not in namespaces:
                namespaces.append(ns)
        for t, v in p["plugin_configuration"].items():
            pc[t] = _merge(pc[t], _resolve(v, read_secret))
    engines = groups["first"] + [y["irl"]] + groups["before_python"] + [y["python"]] + groups["last"] + [y["cpp"]]
    return {"rule_engines": engines, "rule_engine_namespaces": namespaces, "plugin_configuration": pc}


def apply(sc: Dict[str, Any], full: Dict[str, Any], read_secret=None) -> bool:
    """Put the owned parts into a server_config dict. Returns True if it changed."""
    want = server_parts(full, read_secret)
    before = json.dumps(sc, sort_keys=True)
    pcfg = sc.setdefault("plugin_configuration", {})
    pcfg["rule_engines"] = want["rule_engines"]
    for t in PLUGIN_TYPES:
        pcfg[t] = want["plugin_configuration"][t]
    sc["rule_engine_namespaces"] = want["rule_engine_namespaces"]
    return json.dumps(sc, sort_keys=True) != before


def foreign(sc: Dict[str, Any]) -> Dict[str, Any]:
    """An existing server_config.json's plugin settings that Yoda does not make itself, as an
    `irods.plugins` mapping (config import-server-config)."""
    pcfg = sc.get("plugin_configuration") or {}
    cat = catalog()
    by_plugin = {}
    for name, e in cat.items():
        re_ = (e.get("defaults") or {}).get("rule_engine") or {}
        if re_.get("plugin_name"):
            by_plugin[re_["plugin_name"]] = (name, re_)
    out: Dict[str, Any] = {}
    engines = pcfg.get("rule_engines") or []
    names = [e.get("plugin_name") for e in engines]
    irl_at = names.index(IRL) if IRL in names else 0
    py_at = names.index(PY) if PY in names else len(names)
    for i, e in enumerate(engines):
        if e.get("plugin_name") in BUILTIN_PLUGINS:
            continue
        pos = "first" if i < irl_at else "before_python" if i < py_at else "last"
        stanza = dict(e, position=pos)
        name = e.get("plugin_name") or e.get("instance_name")
        if e.get("plugin_name") in by_plugin:
            name, default = by_plugin[e["plugin_name"]]
            stanza = _diff(default, stanza)
        out[name] = {"rule_engine": stanza} if stanza else {}
    ns = [n for n in (sc.get("rule_engine_namespaces") or []) if n != ""]
    if ns:
        out.setdefault("imported", {})["rule_engine_namespaces"] = ns
    for t in PLUGIN_TYPES:
        if pcfg.get(t):
            out.setdefault("imported", {}).setdefault("plugin_configuration", {})[t] = pcfg[t]
    return out


def _diff(base: Any, have: Any) -> Any:
    """What `have` sets differently from `base` (dicts recursively), {} when nothing."""
    if isinstance(base, dict) and isinstance(have, dict):
        out = {}
        for k, v in have.items():
            if k not in base:
                out[k] = v
            elif base[k] != v:
                d = _diff(base[k], v)
                out[k] = d if isinstance(base[k], dict) and isinstance(v, dict) else v
        return out
    return have


# --- packages --------------------------------------------------------------------------------------

def detect_dist() -> str:
    """noble, el9, ... from /etc/os-release."""
    osr = {}
    with open("/etc/os-release") as fh:
        for line in fh:
            if "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                osr[k] = v.strip('"')
    if osr.get("VERSION_CODENAME") and "debian" in (osr.get("ID_LIKE", "") + " " + osr.get("ID", "")):
        return osr["VERSION_CODENAME"]
    return "el" + osr.get("VERSION_ID", "").split(".")[0]


def is_deb(dist: str) -> bool:
    return not dist.startswith("el")


def packages(names: List[str], dist: str, irods_version: Optional[str] = None,
             versions: Optional[Dict[str, str]] = None,
             cat: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """What to install for these catalog entries: {"repo": [pinned package specs for apt/dnf],
    "files": [{name, url, sha256}], "names": [package names]}. The iRODS repository names
    plugin builds <version>-0+<irods>~<dist> (deb) and <version>-0.<dist>+<irods> (rpm)."""
    cat = catalog() if cat is None else cat
    versions = versions or {}
    out: Dict[str, Any] = {"repo": [], "files": [], "names": []}
    for n in names:
        e = cat.get(n)
        if e is None:
            raise PluginError(f"{n}: not in the plugin catalog (yoda-admin plugins list)")
        if e.get("local"):
            continue
        if e.get("available") is False:
            raise PluginError(f"{n}: no build for the iRODS release of this Yoda release yet "
                              f"({e.get('unavailable_reason', 'see the catalog entry')})")
        if "package" in e:
            irods = irods_version or e["irods_version"]
            if irods != e["irods_version"] and n not in versions:
                raise PluginError(f"{n}: the catalog pins a build for iRODS {e['irods_version']}, not {irods}; "
                                  f"set irods.plugins.{n}.version to a release built for iRODS {irods}")
            v = versions.get(n) or e["version"]
            spec = (f"{e['package']}={v}-0+{irods}~{dist}" if is_deb(dist)
                    else f"{e['package']}-{v}-0.{dist}+{irods}")
            out["repo"].append(spec)
            out["names"].append(e["package"])
        else:
            f = (e.get("files") or {}).get("deb" if is_deb(dist) else "rpm")
            if not f:
                raise PluginError(f"{n}: no {'deb' if is_deb(dist) else 'rpm'} package in the catalog")
            out["files"].append({"name": n, "url": f["url"], "sha256": f["sha256"]})
            out["names"].append(n)
    return out


def wanted_names(full: Optional[Dict[str, Any]], cat: Dict[str, Dict[str, Any]]) -> List[str]:
    """Catalog entries to install: those marked always (Yoda's own microservices) and the enabled ones."""
    names = [n for n, e in cat.items() if e.get("always")]
    for p in enabled(full or {}, cat):
        if p["catalog"] is not None and p["name"] not in names:
            names.append(p["name"])
    return names


def install(names: List[str], dist: str, extra_files: List[str], versions: Dict[str, str],
            dry_run: bool = False) -> List[str]:
    """Install catalog packages (and local package files) with apt or dnf. Returns the commands."""
    pk = packages(names, dist, versions=versions)
    tmp = tempfile.mkdtemp(prefix="yoda-plugins-")
    files = list(extra_files)
    for f in pk["files"]:
        dst = os.path.join(tmp, os.path.basename(f["url"]))
        if not dry_run:
            with urllib.request.urlopen(f["url"], timeout=120) as r, open(dst, "wb") as fh:
                fh.write(r.read())
            with open(dst, "rb") as fh:
                got = hashlib.sha256(fh.read()).hexdigest()
            if got != f["sha256"]:
                raise PluginError(f"{f['url']}: sha256 {got}, the catalog says {f['sha256']}")
        files.append(dst)
    cmds = []
    if pk["repo"] or files:
        if is_deb(dist):
            cmds.append(["apt-get", "update", "-qq"])
            cmds.append(["apt-get", "install", "-y", "-qq", "--no-install-recommends"] + pk["repo"]
                        + [f if f.startswith("/") else "./" + f for f in files])
        else:
            cmds.append(["dnf", "-y", "-q", "install"] + pk["repo"] + files)
    for c in cmds:
        print("+ " + " ".join(c), flush=True)
        if not dry_run:
            subprocess.run(c, check=True, env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"))
    return [" ".join(c) for c in cmds]


def missing_objects(full: Dict[str, Any]) -> List[str]:
    """Shared objects the enabled plugins need that are not installed. Empty where no iRODS
    server is installed (the portal and DavRODS read the same yoda.yml)."""
    found = [d for d in PLUGIN_DIRS if os.path.isdir(os.path.join(paths.p(d), "rule_engines"))]
    if not found:
        return []
    plugin_dir = found[0]
    base = paths.p(plugin_dir)
    out = []
    for p in enabled(full):
        need = list((p["catalog"] or {}).get("shared_objects") or [])
        if p["rule_engine"] and p["rule_engine"].get("plugin_name"):
            need.append(f"rule_engines/lib{p['rule_engine']['plugin_name']}.so")
        for so in dict.fromkeys(need):
            if not os.path.exists(os.path.join(base, so)):
                out.append(f"{p['name']}: {plugin_dir}/{so} is not installed")
    return out


def describe(full: Dict[str, Any]) -> List[Dict[str, Any]]:
    cat = catalog()
    on = {p["name"] for p in enabled(full, cat)}
    configured = set(((full.get("irods") or {}).get("plugins") or {}))
    rows = []
    for n, e in sorted(cat.items()):
        rows.append({"name": n, "kind": e.get("kind"), "description": e.get("description", ""),
                     "always": bool(e.get("always")), "enabled": n in on or bool(e.get("always")),
                     "source": "site" if e["_source"].startswith(os.path.join(paths.ETC, "plugins")) else "yoda",
                     "package": e.get("package") or ("local" if e.get("local") else "file"),
                     "version": e.get("version"), "irods_version": e.get("irods_version")})
    for n in sorted(configured - set(cat)):
        rows.append({"name": n, "kind": "rule_engine", "description": "(not in the catalog: described in yoda.yml)",
                     "always": False, "enabled": n in on, "source": "yoda.yml", "package": "-",
                     "version": None, "irods_version": None})
    return rows


def show(name: str) -> Dict[str, Any]:
    cat = catalog()
    if name not in cat:
        raise PluginError(f"{name}: not in the plugin catalog")
    return {k: v for k, v in cat[name].items() if not k.startswith("_")}


def dropin_path(name: str) -> str:
    return os.path.join(paths.ETC, "yoda.d", f"40-plugin-{name}.yml")


def enable(name: str, profile: Optional[str] = None) -> Dict[str, Any]:
    """Turn a catalog plugin on in a drop-in of its own, yoda.d/40-plugin-<name>.yml.

    The settings are the catalog entry's <profile>.config (e.g. `quickstart`), else empty (the
    entry's defaults apply). The configuration is validated, and the plugin's generated secrets
    made, as `secrets init` would; a drop-in that does not validate is removed again.
    Returns {"dropin": path, "secrets": [generated names]}."""
    from . import config as cfgmod, secrets  # noqa: PLC0415  (secrets imports this module)
    entry = show(name)
    conf = ((entry.get(profile) or {}).get("config") or {}) if profile else {}
    path = dropin_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    how = f" --profile {profile}" if profile else ""
    with open(path, "w") as fh:
        fh.write(f"# Written by yoda-admin plugins enable {name}{how}. Settings: docs/plugins.md; "
                 f"defaults: yoda-admin plugins show {name}\n")
        yaml.safe_dump({"irods": {"plugins": {name: conf}}}, fh, sort_keys=False)
    errors = cfgmod.validate(cfgmod.load(paths.ETC), paths.RULESET_ROOT)
    if errors:
        os.remove(path)
        raise PluginError("the configuration with this plugin is not valid:\n  " + "\n  ".join(errors))
    wanted = set((entry.get("secrets") or {}))
    made = [s for s in secrets.init() if s in wanted]
    return {"dropin": path, "secrets": made}


def disable(name: str) -> bool:
    """Remove the drop-in `enable` wrote; True when there was one."""
    path = dropin_path(name)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False
