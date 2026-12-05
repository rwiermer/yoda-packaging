# Developing and testing a portal theme

A portal theme changes how the Yoda portal looks without changing its code: a logo, colours, the
home page text, or a replacement for any of the portal's Jinja templates. This guide sets up a
loop where an edit to a theme shows on the next page load, and a check that renders every page as
every kind of user before you ship the theme.

It works on the quickstart stack, with or without development mode. You only need
`./yoda dev up` ([development.md](development.md)) to change the portal's own code or its stock
templates. For a metadata schema form, which is not a theme, see
[Metadata schema forms](#metadata-schema-forms) at the end.

## The loop in five commands

```sh
cd deploy/quickstart
./yoda up && ./yoda demo          # the stack, plus demo users, groups and sample data
./yoda theme new mysite           # config/themes/mysite, a starter you can edit
./yoda theme use mysite           # make it the active theme
$EDITOR config/themes/mysite/index_not_authenticated.html   # reload https://localhost to see it
./yoda theme check                # lint, then every page as every demo user
```

`./yoda theme new mysite --from vu` starts from one of the portal's own themes instead
(`uu_dag`, `uu_geo`, `vu`, `wur` and others; the full list is in the portal's `themes/`
folder). A theme you already have, such as a git repository, can be cloned or copied into
`config/themes/<name>` directly.

## What a theme contains

A theme is a directory. The portal looks in it before it falls back to its own files, so every
file in a theme replaces the stock file with the same name. Anything a theme does not have comes
from the portal unchanged.

| In the theme | Replaces | Served as |
|---|---|---|
| `index.html`, `navigation.html`, ... (top level) | the template of that name in `general/templates/general/` | |
| `vault/browse.html`, `research/browse.html`, ... | that module's template (`vault/templates/vault/browse.html`) | |
| `static/img/logo.svg`, `static/css/yoda-portal.css`, ... | the file in the portal's `static/` | `/assets/img/logo.svg` |
| `group_manager/static/group_manager/...` | that module's static file | `/group_manager/assets/...` |
| `scss/` | nothing: the sources for `./yoda theme css` (below) | not served |

Good first targets:

| To change | Put in the theme |
|---|---|
| The logo (light and dark mode) | `static/img/logo.svg` and `static/img/logo_dark.svg` |
| The home page picture | `static/img/frontpage_banner.jpg` |
| The home page text, signed out and signed in | `index_not_authenticated.html`, `index_authenticated.html` |
| The menu bar | `navigation.html` |
| The About dialog (click the version number) | `about.html` |
| Colours and fonts | `static/css/yoda-portal.css`, built with `./yoda theme css` |

Rules worth knowing before you start:

- **A theme template replaces the stock one completely.** It cannot extend the template it
  replaces (an `index.html` that does `{% extends 'index.html' %}` extends itself). Extend
  `base.html` and fill its blocks, or override a smaller template such as
  `index_not_authenticated.html`, which `index.html` includes.
- **A replaced template stops including what it used to.** If your `index.html` no longer
  includes `index_authenticated.html`, a theme version of that file is never used.
- **Copy a stock template from the version you run.** `./yoda theme new` copies from the running
  portal. A copied template no longer follows upstream changes, so keep overrides few and small.
- **Templates are server-side code.** A theme template sees the portal's whole configuration
  (`config`), so review theme templates as you review code.
- **The portal reads the theme as another user** (UID 10001 in the containers). Files need to be
  world-readable, as with a default umask of 022. `./yoda theme new` and `css` set this.

## What is live, and what needs `./yoda theme use`

The quickstart's `config/yoda.yml` sets `environment: development`, which turns on template
reloading. So:

| You change | Visible |
|---|---|
| A template that the theme already had when the portal started | on the next page load |
| A static file (logo, CSS, image), new or changed | on the next page load. The portal sends static files with `Cache-Control: no-cache` |
| A **new** template, overriding one the portal had already used | after `./yoda theme use <name>`: the portal keeps using its cached stock template until its processes restart |
| A **new** theme directory | after `./yoda theme use <name>`, which restarts the portal once so it can find the theme |

`./yoda theme use` restarts the portal container, refreshes the theme links and clears the template
cache, so signed-in users sign in again. Site themes also take precedence when they share a name
with a bundled theme; use this command again after adding or removing such an override.

Switch with `./yoda theme use` rather than the theme menu on the portal's admin page. Both save
the same setting, but in Yoda 2.1.4 the admin page keeps serving templates of the previous theme
that the new one does not have, until the portal restarts.

`portal.theme` in `config/yoda.yml` only sets the theme of a new installation. The portal saves
the active theme in its own settings file on first start (`admin_settings.json`), and that file
wins from then on. `./yoda theme use` and the admin page change that file.

## Colours: `./yoda theme css`

The portal's look comes from one compiled stylesheet, `static/css/yoda-portal.css`: Bootstrap 5
with Yoda's components, built from SCSS. Upstream's `vu` and `wur` themes are such builds.
`./yoda theme css` does the same build for your theme, in a Node.js container, with the
Bootstrap version the portal pins:

```sh
./yoda theme css mysite            # first run: adds scss/build.scss and scss/_variables.scss, then builds
$EDITOR config/themes/mysite/scss/_variables.scss    # $primary, $navbar-bg, $link-color, fonts ...
./yoda theme css mysite --watch    # rebuilds on every save; reload the page to see it. Ctrl-C stops.
```

The first run copies the default UU theme's variables and build file into `scss/`. The build
also reads the portal's Yoda and Bootstrap SCSS, so `scss/` only holds what you change. It writes
`static/css/yoda-portal.css` and its source map, which the portal then serves instead of its own.
The npm packages are cached in `config/dev/sass/`.

## Testing a theme: `./yoda theme check`

```sh
./yoda theme check [NAME]                       # NAME: the active theme when left out
./yoda theme check --screenshots shots/         # also a PNG of every page, through a real browser
./yoda theme check --screenshots shots/ --dark  # the same in dark mode
./yoda theme check --users anonymous,researcher # fewer users, for a faster run
```

It runs in three steps and exits with status 1 when any of them fails:

1. **Lint**, inside the portal container with the portal's own Jinja:
   - every template parses (syntax errors with file and line);
   - every template replaces a stock template, or another theme template includes it. A file
     with another name is never used: a typo, the wrong directory, or `.htm`;
   - every template the theme extends or includes exists;
   - every other file sits where the portal serves assets from, with a name the portal accepts
     (no spaces). A logo in the theme's top directory instead of `static/img/` is never served;
   - every file is readable by the portal.
2. **Pages**: signs in as `rods` and each demo user, and requests every page of the portal with
   the demo data: home, research browser, metadata form, vault, group manager, statistics,
   search, file viewer, the user pages, the admin page for `rods`, and a missing page for the 404
   template. Each must answer as expected with a complete HTML page. It then fetches every
   `/assets/` file those pages refer to, and compares each file in the theme's static folders
   with what the portal serves. The check also requires the requested theme to be active.
   Asset comparisons do not prove that a template is rendered; edit the template and reload its
   page to verify the change.
3. **Portal log**: any error the portal logged during the run, one line per distinct error, such
   as `jinja2.exceptions.TemplateNotFound: header.html`.

Example, a theme with a mistake in `navigation.html`, which every page includes:

```text
== lint
ERROR navigation.html:12: Expected an expression, got 'end of statement block'
lint: 1 errors, 0 warnings
== pages
FAIL anonymous /: HTTP 500 (expected 200)
...
== portal log since the check started
     12 jinja2.exceptions.TemplateSyntaxError: Expected an expression, got 'end of statement block'
      1 ERROR in app: Exception on / [GET]
THEME CHECK FAILED (mysite)
```

The demo users see different pages and menus, so a template that uses `g.user`, the user's role
or a module switch can break for only some of them:

| User | Sees |
|---|---|
| (signed out) | the home page and the sign-in page |
| `rods` | everything, including the admin page |
| `researcher` | two research groups with sample data, can edit |
| `viewer` | `research-demo-project`, read-only |
| `groupmanager` | manages both groups in the group manager |
| `datamanager` | the vault and data manager actions of the `demo` category |

Without `./yoda demo`, the check signs in as `rods` and anonymous only, and says so.

Steps 2 and 3 run with `python3` on this machine when it has the `requests` package, and
otherwise in the portal image on the host network. On macOS, install `requests`
(`python3 -m pip install requests`): Docker Desktop does not give containers the host network by
default.

### Screenshots

`--screenshots DIR` also opens every page in headless Chromium and saves a full-page PNG per user
and page, named like `researcher--research-browse-dir-research-demo-project.png`. Unlike step 2,
this runs the pages' JavaScript, so the file lists and forms are filled in, and the check also
reports JavaScript errors and failed requests in the browser. The browser runs on this machine
and needs Python with `requests` and `playwright`:

```sh
python3 -m pip install requests playwright && python3 -m playwright install chromium
```

To compare against the stock look, take a second set with the default theme and compare the two
folders side by side:

```sh
./yoda theme check mysite --screenshots shots/mysite
./yoda theme use uu && ./yoda theme check --screenshots shots/uu && ./yoda theme use mysite
```

A full run with screenshots takes about a minute, the checks alone a few seconds.

### By hand

Some things a check cannot judge: whether the theme looks right, contrast, and narrow screens.
Open <https://localhost> (or your `--https-port`), sign in as a demo user (password in
`config/demo_user_password`), and switch to dark mode under the user menu, Settings. A private
browser window per user lets you compare roles side by side. Your browser's responsive design
mode shows the phone layout.

## Shipping the theme

- **On a package installation**, put the theme in `/etc/yoda/themes/<name>/` and restart the
  portal (`systemctl restart yoda-portal`), which links it, then choose it on the portal's admin
  page. Themes in `/etc/yoda/themes` win over portal themes with the same name. Turn off
  `environment: development` in production: it also turns off template reloading.
- **In the quickstart**, the theme in `config/themes/` is already where it belongs: it is
  mounted at `/etc/yoda/themes`, the same place.
- **Upstream**, a theme lives in the portal repository under `themes/<name>/`, its SCSS in
  `static/src/build_<name>.scss` and `static/src/<name>/`. Develop it in your portal clone
  (`./yoda dev up` mounts it) and use `./yoda theme check <name>` as above.

A portal with Redis (production installations, not the quickstart) caches some pages per
session for up to an hour. After a theme change there, users may need to sign in again to see
it everywhere.

## Metadata schema forms

The metadata form is not a theme. It is generated from a JSON schema in the ruleset:
`schemas/<name>/metadata.json` (fields and validation) and `uischema.json` (layout and widgets).
`yoda-admin zone upgrade` copies the schemas to `/<zone>/yoda/schemas/` in iRODS, and a group
uses the schema chosen in the group manager. To develop one:

```sh
./yoda dev up                                   # the ruleset clone in src/yoda-ruleset is mounted
cp -r src/yoda-ruleset/schemas/default-3 src/yoda-ruleset/schemas/mysite-1
$EDITOR config/yoda.yml                         # content.schemas: add  mysite-1: {active: true}
./yoda up                                       # applies yoda.yml, syncs the new schema
# after each edit of metadata.json or uischema.json:
./yoda admin zone upgrade                       # copies the changed files to iRODS
```

A group's schema is fixed when the group is created. Make a test group with the new schema, in
the group manager as `rods` (Add group, Metadata schema), or from the command line:

```sh
./yoda compose exec -T -u irods provider irule -r irods_rule_engine_plugin-irods_rule_language-instance \
  'uuGroupAdd("research-schema-test", "demo", "test", "mysite-1", "", "Schema test", "unspecified", "", "False", *s, *m);
   uuGroupUserAdd("research-schema-test", "researcher", *s2, *m2); writeLine("stdout", "*s *m *s2 *m2")' null ruleExecOut
```

Then sign in as `researcher`, make a folder in `research-schema-test` and open its metadata form.
The form reads the schema on each load, so after `zone upgrade` a reload shows the change.
`./yoda theme check` does not test schemas.
