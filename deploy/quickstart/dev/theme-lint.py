"""Static checks of a portal theme, run by `./yoda theme check` inside the portal container with the
portal's own Python and Jinja. No portal import: it reads the templates and the theme from disk.

Usage: theme-lint.py <theme name>   (exit 1 on errors)

Checks:
  - every template parses (syntax errors with file and line);
  - every template overrides a stock template, or is included by one in the theme: a file with
    another name (a typo, or the wrong directory) is silently never used;
  - every template the theme extends, includes or imports exists;
  - every other file is where the portal serves theme assets from: static/... (URL /assets/...)
    or <module>/static/<module>/... (URL /<module>/assets/...), with a name the portal accepts;
  - every file is readable by the portal.
"""
import json
import os
import re
import sys

from jinja2 import Environment, TemplateSyntaxError, meta
from werkzeug.utils import secure_filename

PORTAL = "/usr/share/yoda/portal"
THEMES = "/var/lib/yoda/portal/themes"
SETTINGS = "/var/lib/yoda/portal/config/admin_settings.json"

name = sys.argv[1]
theme = os.path.join(THEMES, name)
errors, warnings = [], []


def rel(p):
    return os.path.relpath(p, theme)


def stock_templates():
    """Template names the portal renders without a theme: general/templates/general (the fallback
    the theme loader uses) and each blueprint's template_folder."""
    names, modules = set(), set()
    gen = os.path.join(PORTAL, "general", "templates", "general")
    for root, _, files in os.walk(gen):
        names |= {os.path.relpath(os.path.join(root, f), gen) for f in files if f.endswith(".html")}
    for mod in sorted(os.listdir(PORTAL)):
        d = os.path.join(PORTAL, mod)
        if not os.path.isdir(d) or mod.startswith((".", "_")) or mod in ("themes", "static", "unit-tests"):
            continue
        for f in os.listdir(d):
            if not f.endswith(".py"):
                continue
            src = open(os.path.join(d, f), encoding="utf-8").read()
            for bp in re.finditer(r"Blueprint\((.*?)\)\s*\n", src, re.S):
                tf = re.search(r"template_folder\s*=\s*['\"]([^'\"]+)['\"]", bp.group(1))
                if re.search(r"static_url_path\s*=\s*['\"]/assets['\"]", bp.group(1)):
                    modules.add(mod)
                if tf:
                    base = os.path.join(d, tf.group(1))
                    for root, _, files in os.walk(base):
                        names |= {os.path.relpath(os.path.join(root, x), base) for x in files if x.endswith(".html")}
    return names, modules


if not os.path.isdir(theme):
    have = sorted(os.listdir(THEMES)) if os.path.isdir(THEMES) else []
    print(f"ERROR theme {name!r} is not installed in the portal. Installed: {', '.join(have) or 'none'}")
    print("      A theme added since the portal started needs ./yoda theme use (or a portal restart).")
    sys.exit(1)

stock, modules = stock_templates()
env = Environment()
templates, others, refs = {}, [], {}
for root, dirs, files in os.walk(theme, followlinks=True):
    dirs[:] = [d for d in dirs if not d.startswith(".") and not (root == theme and d in ("scss", "node_modules"))]
    for f in files:
        p = os.path.join(root, f)
        if f.startswith("."):
            continue
        if not os.access(p, os.R_OK):
            errors.append(f"{rel(p)}: not readable by the portal (UID {os.getuid()}); chmod a+r")
            continue
        if f.endswith(".html") and not rel(p).split(os.sep)[0] == "static" and "/static/" not in rel(p):
            templates[rel(p)] = p
        else:
            others.append(p)

for tname, p in sorted(templates.items()):
    try:
        ast = env.parse(open(p, encoding="utf-8").read(), tname, p)
    except TemplateSyntaxError as e:
        errors.append(f"{tname}:{e.lineno}: {e.message}")
        continue
    except UnicodeDecodeError:
        errors.append(f"{tname}: not UTF-8")
        continue
    refs[tname] = {r for r in meta.find_referenced_templates(ast) if r}

used_by_theme = set().union(*refs.values()) if refs else set()
for tname in sorted(templates):
    if tname in stock:
        continue
    if tname in used_by_theme:
        continue
    near = [s for s in stock if os.path.basename(s) == os.path.basename(tname)]
    hint = f" (did you mean {', '.join(sorted(near))}?)" if near else ""
    warnings.append(f"{tname}: overrides no portal template and no theme template includes it, so it is never used{hint}")
for tname, rs in sorted(refs.items()):
    for r in sorted(rs):
        if r not in stock and r not in templates:
            errors.append(f"{tname}: refers to template {r!r}, which neither the theme nor the portal has")
        if r == tname:
            errors.append(f"{tname}: extends or includes itself; a theme template replaces the stock one with the "
                          "same name, so it cannot extend it (extend base.html, or override a smaller template)")

served = []
for p in sorted(others):
    r = rel(p).split(os.sep)
    if r[0] == "static" and len(r) > 1:
        url, stock_file = "/assets/" + "/".join(r[1:]), os.path.join(PORTAL, *r)
    elif len(r) > 3 and r[1] == "static" and r[2] == r[0]:
        if r[0] not in modules:
            warnings.append(f"{rel(p)}: {r[0]!r} is not a portal module with assets "
                            f"({', '.join(sorted(modules))}), so this file is never served")
            continue
        url, stock_file = f"/{r[0]}/assets/" + "/".join(r[3:]), os.path.join(PORTAL, *r)
    elif r[0] == "scss" or r[-1] in ("README.md", "theme.json"):
        continue
    else:
        warnings.append(f"{rel(p)}: never served. Assets go in static/... or <module>/static/<module>/...")
        continue
    if any(part != secure_filename(part) for part in r):
        warnings.append(f"{rel(p)}: the portal refuses this file name (spaces or special characters)")
        continue
    served.append((url, "overrides" if os.path.exists(stock_file) else "adds"))

try:
    active = json.load(open(SETTINGS)).get("YODA_THEME")
except Exception:
    active = None

print(f"Theme {name}: {len(templates)} templates, {len(served)} assets served")
for tname in sorted(templates):
    print(f"  template {tname}{'' if tname in stock else '  (theme only)'}")
for url, how in served:
    print(f"  asset    {url}  ({how})")
for w in warnings:
    print(f"WARNING {w}")
for e in errors:
    print(f"ERROR {e}")
if active != name:
    print(f"NOTE the active theme is {active!r}, not {name!r}: ./yoda theme use {name}")
print(f"lint: {len(errors)} errors, {len(warnings)} warnings")
sys.exit(1 if errors else 0)
