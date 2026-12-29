# Doc Parse

A web tool around the configuration of an AUTOSAR basic software. It changes the ARXML files, by hand, with Excel or
from a DBC file. Your build tool generates the code from them. Then it shows what the change did to the code (C files,
headers and CSV), to review it and to make documents from it: Excel, Word and JSON.

The first page has the two tools. Choose one there, then load or open a project. Both work on the same project, and the
switch at its top goes from one to the other:

- **Doc Parse** reviews the generated code, and makes documents from it.
- **ARXML Generator** changes the ARXML files, and makes new events, DTCs, DIDs, routines, NvM blocks and CAN messages.

| To | Use |
|---|---|
| Change the configuration | **ARXML Generator**: all containers as tables, see [Change the ARXML](#change-the-arxml) |
| Review a change | **Changes**: two uploads or two variants, by object, by line of code, and by setting |
| Review the source | **Source code**: all files, a search in all of them, and a way from a line to its event, DTC or signal |
| See what hangs together | **Graph**: an event with its DTC and the functions that it blocks, or a CAN message with its signals, as a drawing |
| Check an attribute | **Ctrl+K** anywhere: a name, a define, or a number such as a DTC code or an event ID |

The generated code has its values in long lists without names, in macros, in packed bits and in
comments. The tool puts the names back, calculates the values, and links the files with each other: all
that they say about one event, one DTC, one CAN message, one signal or one NVRAM block is in one place.

## Start

Docker is all it needs:

```bash
cp .env.example .env
docker compose up --build -d
```

Then open <http://localhost:8090>. This is without a login, for one person on the own PC. For a team, see
[Login](#login). **Try the example** shows the tool with invented data.

The other settings are optional, and `.env.example` describes each of them. Behind a company
proxy, `HTTPS_PROXY` and `COMPANY_CA_FILE` are for the login and for loading from GitHub or Bitbucket.

## Login

`LOGIN` in `.env` has to say which one it is:

| | |
|---|---|
| `LOGIN=none` | **On your own PC.** Everybody who can reach the page can do everything, so leave `BIND_ADDRESS` as it is. Workspaces are there to sort projects, without anything about sharing |
| `LOGIN=microsoft` | **For a team.** Everyone signs in with Microsoft Entra ID (Azure AD), as in Meadas (meas-viewer), and has own [workspaces](#workspaces-and-sharing) |

The server does not start if the two IDs below are missing with `microsoft`, or are there with `none`. So a mistake
does not open the server of a team.

For `LOGIN=microsoft`:

1. **App registration** in the Microsoft Entra admin center:
   - Account type: this organization only
   - Platform: **Single-page application**, redirect URI `http://localhost:8090/`, with the slash at the end. For a
     team, also `https://<your-server>/`
   - No client secret, and no API permissions beyond `openid` and `profile`
2. **`.env`**: `LOGIN=microsoft`, `AAD_TENANT_ID` is the directory (tenant) ID, and `AAD_CLIENT_ID` the application (client) ID.
3. **For a team**, put the tool behind a proxy with HTTPS, because browsers only allow the login with HTTPS or on
   `localhost`. The proxy has to pass on the `Host` header. Set `ALLOWED_HOSTS` to the name of the page.

The browser and the backend both need to reach `login.microsoftonline.com`. If signing in ends with "The server cannot
reach Microsoft to check the login", the reason is in `docker compose logs backend`.

- Every member of the organization can sign in; guests cannot. `AAD_ALLOWED_DOMAINS` limits it further.
- A session lasts 12 hours. An account that is disabled in Entra ID loses access when its session ends.

**Update from a version without login:** the projects that are there belong to nobody at first, and nobody can open
them. Set `ADMINS` to your user name, such as `["ann@example.com"]`, before you start the new version. The first
administrator who signs in gets them in the workspace **From before the login**, and can share or move them. With
`LOGIN=none`, they are simply in **My workspace**.

**Change from `none` to `microsoft`:** the workspaces so far belong to "Local user". An administrator finds them with
**Show the workspaces of all people**, and can give them to somebody with **Share**, **Change the owner**. In the other
direction, everything of everybody can be opened without a login.

## Workspaces and sharing

This is about `LOGIN=microsoft`. Each project is in a workspace. Everyone starts with **My workspace**, which nobody else can open, and can make more of
them, for example one for each team. The name of the workspace on the first page leads to the others.

| To | Use |
|---|---|
| Share a workspace | **Share**, then a part of the name of the person. They must have signed in here once |
| Share it with a link | **Share**, **Link**. Choose if it only leads there, or also lets everybody in who signs in, to view or to edit |
| Share one project with everyone | **Share or move** in its row, **Everybody who signs in here can view it** |
| Move a project to another workspace | **Share or move** in its row. Its versions and reviews go with it |
| Rename, delete or leave a workspace | **Share**, or **People** if it is of somebody else |

| Role | Can |
|---|---|
| **Can view** | Open, compare and download everything in the workspace |
| **Can edit** | Also upload, refresh, review, move and delete projects |
| **Owner** | Also share, rename and delete the workspace, and share a project with everyone |

- **Asking for access:** who opens a link to something that is not shared can ask for it. The answer does not say if it
  exists. The owner sees the question on the first page, and the other page opens by itself.
- A link that lets people in never takes a right away. After it was switched off, it never works again, but who is in
  stays in.
- **Deleting a workspace** deletes its projects for good. The first workspace of a person always stays.
- **Administrators**, named in `ADMINS`, can do in every workspace what its owner can do, and make somebody else the
  owner, for example when a person leaves the team. So name only few people.

## What goes in

- **A folder.** Choose it or drop it in the page. Only `.c`, `.h`, `.csv`, `.txt` and `.arxml` files are sent.
- **An archive**: ZIP, TAR, TGZ, TAR.XZ or TAR.BZ2.
- **A repository on GitHub or Bitbucket Cloud**: its address, and a branch, tag or commit if it is not the default branch.
  A private one needs a token that can read its contents. For GitHub Enterprise, add the server to `GITHUB_HOSTS`.
  The address can also be the link of a folder, as the browser shows it: `https://github.com/owner/name/tree/main/Demo/bsw`,
  or `https://bitbucket.org/workspace/name/src/main/Demo/bsw`.
  Only the files that are needed are loaded, so the rest of the repository can be as large as it wants. With a folder,
  these are the files in it, `inc` and `cfg` next to `gen`, and all headers that belong to no other variant.
  - For Bitbucket, the token is an API token with the scope `read:repository:bitbucket`, or an access token of the
    repository that can read it. App passwords do not work.
  - If `GITHUB_HOSTS` is in your `.env` from before, add `"bitbucket.org"` to it. Without it, Bitbucket is refused.
  - Bitbucket Data Center, on a server of your company, cannot be read. Upload a folder or an archive instead.

**When the files on your PC change**, click **Refresh** at the top of the project. Nothing has to be deleted or
uploaded again: only the files that are different are sent, and only the variants that use them are read again.
Links to the project stay the same.

- Chrome and Edge remember the folder, on `localhost` or with HTTPS. Choose or drop it once. As long as the
  browser allows it, reloading the page (F5) is enough. After a restart of the browser, it can ask again.
- Other browsers cannot remember it, so **Refresh** asks for the folder each time. The same is true for a project
  from an archive, or from before this version, the first time.
- Each refresh keeps the version before. **What changed** next to the button compares the two, and **Changes** starts
  with this comparison too. If you refresh while you look at a comparison, it stays with the same old version.
- **Version 3** at the top lists all of them, to open one or to see what changed since then. The last 10 stay
  (`KEEP_VERSIONS`). Tick **Keep** for one that must stay longer, such as a release. A file that did not change needs
  no room on the disk again.
- A review stays as long as the difference is the same one, see **Review** below.

Every folder inside a folder `gen` is one variant:

```
<project>/<any name>/gen/VARIANT_A/...
                         VARIANT_B/...
                         VARIANT_B/<board>/...   replaces files of VARIANT_B that have the same name
                     inc/ cfg/ ...               headers
```

Without `gen`, a folder with files such as `CanIf_PBcfg.c` is one variant. The first 12 variants are read
at once. Others, and those that replace files, are read when they are opened.

A number such as `data2` gets the names of its bits from the comment behind it in the header
(`uint32 data2;  // Category, ..., EventPriority, ...`), listed from the lowest bit. They are used if
there are as many names as parts in the value, else the notes of the table say so. A single name,
as in `uint8 data1;  // EnableConditions`, becomes part of the column name.

Load the headers of the static code too if you have them: they have the names of the fields and the
values of many constants. Without them, the names come from the comments, and what is missing is listed
under **Notes**.

## Change the ARXML

Choose **ARXML Generator** on the first page, or at the top of a project. It has every container of every module, such as all `ComSignal`, as a table.
A folder with only ARXML files works too, before there is any code.

This is the same for all modules, such as Com, CanIf, PduR, Dem, FiM, NvM and Dcm. Some ways are for some of them only: the
**lists** of events and DTCs (Dem and FiM), DIDs and routines (Dcm) and blocks (NvM), and the DBC file for the CAN messages.

1. **Change** a value with a click, or many at once.
2. **Save to my PC** writes the changed files into your folder. **Changed here** shows before what is different.
3. **Generate** the code with your build tool, as always, for example with ISOLAR or the BCT. The tool does not start it.
4. **Refresh** loads the new code. **What changed** next to it shows what your change did.

| To | Use |
|---|---|
| Change a value | Click it. The values that the others of its kind have are there to choose, and for a reference the containers that it can go to |
| Change many | Tick the rows, **Set a value**. Or **Excel and CSV**: download the table, change it, and load it again |
| Rename | Click the name, **Rename**. All references to it in the files change too |
| Copy, delete, make a new one | Click the name, or **New** above the table. Deleting can also delete the references to it |
| Take something back | **Changed here**, **Take back**, for the last 30 steps. **Discard all** goes back to the files of the PC |

- **Only what you change is different in a file.** Comments, order and spaces of all the rest stay as they are, so the
  difference in git is small.
- **Several variants** can have containers with the same path. Choose a folder at the top left, and names and references
  are only looked up in it.
- **Chrome and Edge** can write into the folder, on `localhost` or with HTTPS. In other browsers, **Save to my PC** gives a
  ZIP file with the same folders.
- **If a file was also changed on the PC**, nothing is overwritten. Refresh, and choose which of the two counts.
- Everybody with **Can edit** changes the same files. What is not on a PC yet is there for all of them.

**Excel and CSV.** The first row has the names of the columns, and one of them is `Name`. So a list of your own works
too, with only the columns that you want to change. Before anything changes, the page shows what will.

- An empty cell deletes the value. A column that is not there changes nothing.
- A new name makes a new container, not another name for the old one.
- A container inside another one says in `Parent` where it is. Both can be new: a Dem event with its debouncing, or a DID
  with its signal and its data. For this, download **all of** the module, and add a row in each of the sheets. The page
  says if something is missing that all others of the kind have.
- A container that is not in the file stays, unless you tick **Delete the containers that are not in the file**.
- Several values, such as the signals of an I-PDU, are in one cell, one in each line.

**One Excel file for the project.** Under **Lists**, **All in one Excel file** gives you a file with what is in the
configuration now, to change and to add to: a guide, and a sheet for events and DTCs, DIDs, routines and NvM blocks. There is also a
file for each of them alone. Fill it in, load it on the same page, look at what will change, and take it over. To see
one that is filled in, open [`examples/project-lists.xlsx`](examples/project-lists.xlsx). It is for the invented example
project, and can be loaded there. For your own project, download it from the page, because it then has your containers.

| Sheet | One row is | It makes |
|---|---|---|
| **Events and DTCs** | An event with its DTC, debouncing, confirmation and aging, indicator, freeze frame, and the FIDs that it inhibits | `DemEventParameter`, `DemDTC` with its attributes, `FiMFID`, `FiMInhibitionConfiguration` |
| **DIDs** | A signal of a DID, with its place, its functions, and who can read and write it | `DcmDspDid`, `DcmDspData`, `DcmDspDidInfo` |
| **Routines** | A parameter of a routine, with its functions and sessions | `DcmDspRoutine` with start, stop and results, `DcmDspCommonAuthorization` |
| **NvM blocks** | A block, with its size, CRC, when it is read and written, and its place in Fee or Ea | `NvMBlockDescriptor` |

- **Dark titles** are needed for a new one. The cell is red as long as it is empty. All others can stay empty, and are then as
  in the most similar one that is there, or as in the one in **Same as**. Above each title is what to write, and its comment
  has the name in AUTOSAR.
- **All attributes** of AUTOSAR for an event, a DID, a routine or a block are in the sheet. Those that few projects need are
  folded: click the **+** above **Same as**. The comment of a title says if your files do not use it yet, and then look if your
  build tool knows it. Only which container several share, such as `DcmDspDidInfoRef`, is not a column. It follows from the
  values. The bits of a mask to control a DID (`DcmDspDidControlEnableMask`) are only in the list under **For experts**.
- **Another debounce counter class** brings its own thresholds and step sizes. Those that are still in the row do not count, unless you change
  them too.
- **Cells with a choice** have a list to click on, with the containers and values of your files.
- **Titles and values** are the terms of AUTOSAR without their prefix: `DemDebounceBehavior` is **Debounce behavior**, and
  `DEM_DEBOUNCE_FREEZE` is `FREEZE`. The full names can be written too.
- **Byte position and length** are in bytes, or `12 bit`.
- **Sessions** have a column each, such as `Read: Extended`. An `x` means possible. Below `All`, no session is checked.
- **Several signals or parameters** have a row each. In the rows below the first one, DID and name can be empty.
- **Several values** are in one cell, one in each line or with commas. `-` takes a value away.
- **The description** is the one of the container in the ARXML file (`DESC`). Your AUTOSAR editor has it too.

**A list of your own**, as Excel or CSV, works too if its titles are the same. Rows above the titles are no problem, and
columns that the tool does not know are left out. A list with names of AUTOSAR as titles works as well: `DemOperationCycleRef`
or `NvMRomBlockDataAddress`, also next to the ones of the sheet. On the page of each list, **For experts** has all attributes that
AUTOSAR 4.0.3, 4.2.2 and R22-11 have for it, and those that only your build tool has, if one of your files uses them. What
nothing uses yet is written as in the standard, and only your build tool can say if it knows it. If two containers have an
attribute with the same name, the column is `Container/Attribute`.

What happens with a list:

- An empty cell leaves a value as it is, and what is not in the list stays. Only an event with no DTC code and no DTC name has no
  DTC, and one with no FIDs has no inhibition.
- What is new is a copy of one that is there, with the next free ID. For Dem and FiM, at least one event, one DTC and one
  inhibition have to be there. DIDs, routines and blocks are made from what the standard says if there is none. Functions, RAM
  and ROM addresses and the block in Fee or Ea are not copied, because two with the same one would be wrong. The page lists
  where they are missing.
- With only a DTC code, the DTC with this code is taken. If there is none, the event's own DTC gets the code if no other event
  has it, or else a new DTC is made. Several events can have the same DTC, and then their rows have to say the same about it.
- Several DTCs, events, DIDs or routines can share one container, such as `DemDTCAttributes`, `DemDebounceCounterBasedClass`,
  `DcmDspDidInfo` or an authorization. If all of them get the same new value, it is changed. If only some do, they get another
  one that has these values, or a new one, and the page says so.
- Warning lamps and callbacks are made if an event does not have them yet. The kind of debouncing of an event that is there
  cannot be changed here.
- What a value only names, such as an operation cycle, a session or a freeze frame class, has to be there already. A function
  (FID) with an unknown name is a new one, and the page lists them, because it can also be a typing mistake.
- The block in Fee or Ea itself has to be made in its own table. A block that is in Fee cannot move to Ea in the list.

**All attributes of Dcm and NvM.** For these two, the tool knows all containers and attributes of AUTOSAR 4.0.3, 4.2.2 and
R22-11, also outside of the lists: sessions, security, services, protocols, PIDs, or `NvMCommon`. In a table, tick **Also
attributes not used yet**. That is also for its Excel and CSV files. A container that is not there yet is under **Add a
container** of the one that it belongs in. If your files are of 4.0, only what 4.0.3 has is offered. References with several
parts, such as `DcmSwcModeRef`, can only be set in your AUTOSAR editor.

**Numbers that are there twice**, such as the ID of a copied event, a DTC code or a DID, are listed under **Overview**, and the
page says so right after a change. Not reported are two variants, DTCs in two fault memories, and IDs that the build tool gives
itself (`IS-AUTO-VALUE`).

**From a DBC file** brings the messages and signals of a DBC or KCD file into Com, PduR, CanIf and EcuC, for the ECU that
you choose in it.

- A message is found by its CAN ID and direction. Its length, its cycle, and the place, size and type of its signals change to
  those of the file.
- A new message is a copy of one that is there, with other values, because the DBC file does not say, for example, which
  hardware object it uses. So there has to be at least one complete message in the same direction.
- Nothing is deleted. Messages that are not in the DBC file are listed.
- Tools do not agree which bit `ComBitPosition` means for a big-endian signal. It is learned from the signals that are
  there, and if there are none, the page asks.
- Multiplexed messages are left out. LDF, SYM and system descriptions in ARXML cannot be read.

**What it does not know:** the definitions of the parameters (ECUC ParamDef) are not read. The type and the possible values come
from the files, so a value outside its range is only found by your build tool, and a parameter that no container has yet
cannot be added here. Only for events, DTCs, Dcm and NvM, the attributes of the standard are known too. IDs that have to be without gaps are up to you, for example after an event was deleted.

## What comes out

| | |
|---|---|
| **Excel** | All rows. One sheet for each table with links between them, one for each kind of object with the file above each column, and sheets with the checks, defines and notes. A value that has a name in the code has a second column with it. |
| **Word** | To read, print or import into Confluence. It has the first 60 rows of each table (`WORD_ROWS`) and at most 8 columns, and says what was left out. Word fills in the list of contents after **Update Field**. |
| **JSON** | Everything, with the raw text, the calculated value, the symbols, the links and the line in the source. |

**Checks** test whether what was read fits together, for example whether each array has as many rows as
its count says, and whether NvM and Fee agree about each block. One that failed is either a mistake in
the configuration, a mix of versions, or a form of code that the tool does not know yet. Look at the
place in the code before you trust the table: each table and row has a link to it.

Three of them are about the CAN bus: no two signals of an I-PDU use the same bits, each signal fits into its
message, and each CAN ID is there only once for each controller and direction. The code does not say reliably which
byte of a signal comes first, so the first two only report what is wrong for each order of the bytes. They
can miss an overlap that depends on it.

In a table, drag the right edge of a column in its header to change the width, or double-click it to fit the text. The
browser remembers it for this table, until **Reset column widths**. Where a cell has a list or more text than there is
room for, the small button in it shows all of it, to read, to mark and to copy.

**Download table** above each table writes the rows that are shown, with the filter and the order, as Excel.

**Changes** puts a variant next to another one, of the same upload or of another upload. For events, DTCs,
CAN messages, signals, functions and NVRAM blocks it shows which are new, gone or changed, and each value
that is different. Objects are found again by their name. One with another name is shown as **renamed**, with
the reason, if it kept a number that nothing else has (the code of a DTC, the ID of a CAN message on its
controller, the persistent ID of an NVRAM block), or if its name and at least 80 % of its values are close and it
fits to only one other object. That is a guess, so look at the reason. What refers to a renamed object is shown as
changed, because the name in it is another one.
A number that only moved, because another object came before it, is no change. What only one of the two has,
such as a file that was not uploaded, is not compared, and the page says so. It also shows tables with
another number of rows, and settings with another value.

Its tab **Source code** has the changed files line by line. Each changed line says which event, DTC or signal it
is about. The date that a generator writes into each file would hide what matters, so changes in comments and
spaces are left out at first, and the page says how many files have only such changes. But a comment can have the
name of a row: untick **Ignore comments and spaces** to see them all.

**Review**: each object, file and setting that differs can be marked as **OK** or **Not OK**, with a comment. Your
name from the login is with it, if there is one. Everybody who can open the project sees it, and it is in the report. To review, you need
**Can edit** for the project on the right side. Objects can be filtered by what is still open
or not OK. A review is for the difference that you saw:

- It stays after a refresh, also if the generator wrote another date or an object got another number because one
  came before it.
- If the difference is another one, it is open again, and the page shows what was said before.
- It belongs to the project on the right side (**To**), for all of its versions, and is deleted with it.

On the first page, tick two projects to compare them.

**Report** at the top of **Changes** makes a document of the comparison. Excel has each difference in a line of its
own, with the result of the review, the comment and the name. Word has the same to read, with the first 60 of each
kind (`WORD_ROWS`). Both say what was not compared.

## Objects: linked across the files

No file has everything about, for example, a diagnostic event. Its settings are in packed bits in
`Dem_Cfg_Events_DataStructures.c`, its number in `Dem_Cfg_EventId.h`, its debouncing in `Dem_Cfg_Deb.h`, its
DTC in `Dem_Cfg_DtcId.h`, and the functions that it blocks in `FiM_Cfg.c`. Under **Objects**, each event is one
row with all of this.

CSV reports such as `Dem_DDL.csv` are not always written again with the code, so they can be old. No value of an
object, no check and no comparison uses them. They can still be opened as a table or as a file, and in the changed
files they are shown only when **Ignore CSV reports** is off.

Open an object to see:

- **its attributes**, each with the line in the source. For events and DTCs they are in groups **by topic**, such
  as debouncing, and what several files say is there once, or with all values if they differ. **By file** shows
  each array with the names of the code, and the reason why it belongs to the event
- **Compare with…**: another object next to it, for example two events, or the same event in two uploads,
  with the lines of code that both are from side by side, and what differs in them marked
- **Used by**: the places in other tables that mean this object, for example the bus-off event of a CAN network
- **The name in all files**: each line that has the name, in all its spellings, also in code and comments

| Objects | Put together from |
|---|---|
| Diagnostic events | Dem (parameters, debouncing, enable conditions, DTC), FiM |
| DTCs | Dem: code, kind, severity, and all events of the DTC |
| Functions with inhibition | FiM: all events that block the function |
| NVRAM blocks | NvM, Fee and the persistent IDs |
| Received and sent CAN messages | CanIf, PduR, Com with the signals |
| Signals | Com, with the CAN message that carries the signal |

**Graph** draws the same links. It starts with how the modules use each other, or with one object: choose it there, or
click **Graph** on its page.

- An arrow goes the way that things happen: an event sets a DTC and blocks a function, a CAN message carries signals.
- **+3** on a node shows its three other neighbours, **−** takes them away again. Of a long list only the first 8 are drawn,
  and the panel at the side has all of them, to copy.
  **Open all** does it for all nodes at once.
- **Way to…** finds how two objects are connected, for example a CAN message and a function, and draws the shortest way.
- Blue arrows go from the chosen node, orange ones go to it. With the mouse on a node, all that is not next to it fades.
- Between modules, a thicker line has more links, and the panel says which tables they are in.
- Drag to move it, and use the wheel to zoom, or the arrow keys, **+**, **−** and **0**. When not all is in sight, a small
  map shows where you are.
- The address keeps what is open, so it can be sent as a link. **Save as picture** makes a PNG of all of it.

What belongs together is found by its number (the row of an array is the ID of the event), by a value that
points to it, by the name of a define, or by the name in a comment. A table that the tool does not
know is added too if at least 60 % of its named rows are such objects, and it is from the same modules.
A row in any other table shows under **Part of** which object it is about.

## Without the page: scripts and build servers

The same reader runs from the command line, for example to stop a build when the generated files do not fit
together. It reads a folder or an archive, and does not change it.

```bash
docker run --rm -v "$PWD:/code:ro" doc-parse-backend python -m app.cli check /code
```

| Command | |
|---|---|
| `check <code>` | Runs all checks. `--junit checks.xml` also writes them in the form that GitLab and Jenkins show as tests |
| `export <code> --out beta.xlsx --variant BETA` | Excel, Word or JSON, by the end of the name. `--module CanIf` takes only some modules |
| `compare <old> <new> --variant BETA --out changes.xlsx` | What is different, and the report as Excel or Word |

It ends with 0 if all is well, with 1 if a check failed, and with 2 if it could not do its work. `compare` ends with
1 only with `--fail-on-change`. Changes that are only in comments, in spaces or in CSV reports do not count.
`--help` after a command shows all of its options. To write a file from the container, add a folder that it
may write to, such as `--user "$(id -u)" -v "$PWD/out:/out"`.

## Limits

- It reads generated configuration, not C in general. `#if` is evaluated, and values are calculated as far
  as all their names are known. A value that cannot be calculated is shown as it is written.
- Modules that the tool does not know by name are read as well, but have no checks and no links of their own.
- An upload has at most 1 GB, with 4 GB of useful files in it, 200 MB for one file, and 100,000 files.
  See `backend/app/config.py`.
- An ARXML file with more than 50 MB can be looked at, but not changed.

## Who can see what

With `LOGIN=none`, everybody who can reach the page sees and can change everything, which is only you as long as it
listens on this PC (`BIND_ADDRESS=127.0.0.1`). Reviews have no name then.

With `LOGIN=microsoft`, only people who have signed in see anything, and only what is in their own workspaces or shared with them, see
[Workspaces and sharing](#workspaces-and-sharing). Administrators can open everything. The name in a review is that of
the login. Reviews from before there was a login have the name that somebody typed.

The page only listens on this PC at first. For more people, use the login, and put it behind a proxy with HTTPS.

Uploaded code stays in the Docker volume `doc-parse_data` until its project is deleted, also the code of earlier
versions and the changed ARXML files. A token for GitHub or Bitbucket is used once, kept only in the memory, and never written to the disk or the log.
Tokens of Microsoft are not stored either. People, workspaces and sessions are in `doc-parse.db` in the same volume, so a
backup needs both.

## Develop

`backend` is FastAPI with Python 3.14 and needs git, `frontend` is React with Vite. Each project
is a folder, and the reading runs in processes of its own. People, workspaces and who can open what are in a small
SQLite database.

```bash
cd backend && pip install -r requirements.lock -e '.[dev]'
LOGIN=none uvicorn app.main:app --reload
```

Or with the login:

```bash
python tests/fake_entra.py &    # stands in for Microsoft, so no app registration is needed
export AAD_AUTHORITY=http://localhost:8765 AAD_CLIENT_ID=dev AAD_TENANT_ID=00000000-0000-0000-0000-000000000001
ADMINS='["ann@example.com"]' uvicorn app.main:app --reload
```

```bash
cd frontend && npm ci && npm run dev
```

Anyone can sign in as anybody with `tests/fake_entra.py`, so never point a real server at it.

Tests: `pytest` and `ruff check .` in `backend`, `npm test` and `npm run build` in `frontend`, and
`infra/smoke-test.sh http://localhost:8090` for the running containers. With `infra/test-login.yml`, add
`http://localhost:8765` to it.

| `backend/app` | |
|---|---|
| `parsing/` | The reader. `__init__.py` says how a file becomes a table |
| `parsing/modules.py` | The modules and what they are for |
| `parsing/objects.py` | Objects: what all files say about one event, one CAN message and so on |
| `parsing/checks.py` | The checks |
| `related.py` | What uses an object, and its name in all files |
| `graph.py` | The neighbours of an object, the way between two, and the links between modules, for the graph |
| `compare.py`, `diff.py` | What is different in two variants or two uploads: in the objects, and in the lines of the files |
| `browse.py` | The source files, the search in them, and what a line is about |
| `arxml/` | Changes ARXML files, also with Excel and from DBC files. `__init__.py` says what is where |
| `reviews.py` | What people say about the differences |
| `export/` | Excel, Word and JSON, and the report of a comparison |
| `cli.py` | The command line |
| `intake.py` | Uploads, with their limits |
| `github.py`, `git.py` | Loads the files that are needed from GitHub or Bitbucket, with git |
| `projects.py`, `main.py` | Projects and the API |
| `refresh.py`, `versions.py` | New files for a project, and its versions from before |
| `sample.py` | The invented example, which the tests use too |

This repository has only invented data. Do not commit real configuration, also not for a test: add the
form of code to `sample.py` instead.

After a change of the dependencies in `pyproject.toml`:

```bash
cd backend && uv pip compile pyproject.toml --python-version 3.14 -o requirements.lock
```
