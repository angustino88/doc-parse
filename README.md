# Doc Parse

A web tool that reads the generated configuration of an AUTOSAR basic software (C files, headers, CSV
and ARXML) and makes documents from it: Excel, Word and JSON, and tables to look at in the browser.

The generated code has its values in long lists without names, in macros, in packed bits and in
comments. The tool puts the names back, calculates the values, and follows the numbers from one module
to another: from a CAN message to its PDU, its signals and the module that gets it, from an event to
its DTC, from an NVRAM block to its place in the flash.

## Start

Docker is all it needs:

```bash
docker compose up --build -d
```

Then open <http://localhost:8090>. **Try the example** shows the tool with invented data.

Settings are optional. Copy `.env.example` to `.env`, it describes each of them. Behind a company
proxy, `HTTPS_PROXY` and `COMPANY_CA_FILE` are for loading from GitHub.

## What goes in

- **A folder.** Choose it or drop it in the page. Only `.c`, `.h`, `.csv`, `.txt` and `.arxml` files are sent.
- **An archive**: ZIP, TAR, TGZ, TAR.XZ or TAR.BZ2.
- **A repository on GitHub**: its address, and a branch, tag or commit if it is not the default branch.
  A private one needs a token that can read its contents. For GitHub Enterprise, add the server to `GITHUB_HOSTS`.

Every folder inside a folder `gen` is one variant:

```
<project>/<any name>/gen/VARIANT_A/...
                         VARIANT_B/...
                         VARIANT_B/<board>/...   replaces files of VARIANT_B that have the same name
                     inc/ cfg/ ...               headers
```

Without `gen`, a folder with files such as `CanIf_PBcfg.c` is one variant. The first 12 variants are read
at once. Others, and those that replace files, are read when they are opened.

Load the headers of the static code too if you have them: they have the names of the fields and the
values of many constants. Without them, the names come from the comments, and what is missing is listed
under **Notes**.

## What comes out

| | |
|---|---|
| **Excel** | All rows. One sheet for each table with links between them, and sheets with the checks, defines and notes. A value that has a name in the code has a second column with it. |
| **Word** | To read, print or import into Confluence. It has the first 60 rows of each table (`WORD_ROWS`) and at most 8 columns, and says what was left out. Word fills in the list of contents after **Update Field**. |
| **JSON** | Everything, with the raw text, the calculated value, the symbols, the links and the line in the source. |

**Checks** test whether what was read fits together, for example whether each array has as many rows as
its count says, and whether NvM and Fee agree about each block. One that failed is either a mistake in
the configuration, a mix of versions, or a form of code that the tool does not know yet. Look at the
place in the code before you trust the table: each table and row has a link to it.

**Compare variants** shows tables with another number of rows, and settings with another value. It does
not compare the rows themselves.

## Limits

- It reads generated configuration, not C in general. `#if` is evaluated, and values are calculated as far
  as all their names are known. A value that cannot be calculated is shown as it is written.
- Modules that the tool does not know by name are read as well, but have no checks and no links of their own.
- An upload has at most 1 GB, with 4 GB of useful files in it, 200 MB for one file, and 100,000 files.
  See `backend/app/config.py`.

## Who can see what

**There is no login.** Everybody who can open the page can see, download and delete all projects. That is
why it only listens on this PC (`BIND_ADDRESS=127.0.0.1`). For more people, put it behind a proxy
that has a login and HTTPS, and set `ALLOWED_HOSTS` to the name of the page.

Uploaded code stays in the Docker volume `doc-parse_data` until its project is deleted. A token for GitHub
is used once, kept only in the memory, and never written to the disk or the log.

## Develop

`backend` is FastAPI with Python 3.14, `frontend` is React with Vite. There is no database: each project
is a folder, and the reading runs in processes of its own.

```bash
cd backend && pip install -r requirements.lock -e '.[dev]' && uvicorn app.main:app --reload
```

```bash
cd frontend && npm ci && npm run dev
```

Tests: `pytest` and `ruff check .` in `backend`, `npm test` and `npm run build` in `frontend`, and
`infra/smoke-test.sh http://localhost:8090` for the running containers.

| `backend/app` | |
|---|---|
| `parsing/` | The reader. `__init__.py` says how a file becomes a table |
| `parsing/modules.py` | The modules and what they are for |
| `parsing/checks.py`, `views.py` | The checks, and the tables across modules |
| `export/` | Excel, Word and JSON |
| `intake.py`, `github.py` | Uploads and downloads, with their limits |
| `projects.py`, `main.py` | Projects and the API |
| `sample.py` | The invented example, which the tests use too |

This repository has only invented data. Do not commit real configuration, also not for a test: add the
form of code to `sample.py` instead.

After a change of the dependencies in `pyproject.toml`:

```bash
cd backend && uv pip compile pyproject.toml --python-version 3.14 -o requirements.lock
```
