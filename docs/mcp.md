# docpdf in apps that can't run commands

Some apps let an assistant use tools but not a command line, such as the chat in Claude Desktop, or [Osaurus](https://osaurus.ai). For those, docpdf has a small server that speaks the Model Context Protocol (MCP). The app starts it on your computer. It opens no network port.

In Claude Code you don't need it: the [plugin](../README.md#use-it-with-claude) uses the command itself.

## Set it up

Install docpdf and LibreOffice first, as in the [README](../README.md#install). Then let docpdf print the settings for your app. It changes nothing by itself.

**Claude Desktop**

```
docpdf mcp connect claude-desktop
```

Open Claude Desktop's settings file in a text editor. If it isn't there, make it.

- On a Mac: `~/Library/Application Support/Claude/claude_desktop_config.json`. Finder hides that folder: choose **Go > Go to Folder** and paste the path without the file name.
- On Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- On Linux: `~/.config/Claude/claude_desktop_config.json`

What to add depends on what the file holds:

- **Nothing, or only `{}`:** replace that with what docpdf printed, from the first `{` to the last `}`.
- **Other settings, but no `mcpServers`:** put only the `"mcpServers": { … }` part inside the outer `{ }`, with a comma between it and what's there.
- **An `mcpServers` part:** add only the `docpdf` entry to that part, with a comma between it and any server that's already there.

Save the file, then quit Claude Desktop and open it again. Closing its window isn't enough.

**Osaurus**

```
docpdf mcp connect osaurus > docpdf.yaml
osaurus config plan docpdf.yaml
osaurus config apply docpdf.yaml --yes
```

The second command shows what the third will change: one new server, `docpdf`. Osaurus marks it as high risk, because it starts a program on your Mac, and adds it only with `--yes`.

In a chat, Osaurus asks you before `convert` writes a PDF. The question shows only while Osaurus is the app in front, so if a conversion seems to hang, switch to Osaurus and look for it. `pages` runs without asking, since it saves nothing.

**Another app**

It has to start the command `docpdf mcp` and talk to it over stdio. `docpdf mcp connect claude-desktop` shows the full path to use.

## What it can do

| Tool | What it does |
|---|---|
| `convert` | Makes a PDF from one Word document, next to the document or in an existing folder you name, and says what docpdf's checks found |
| `pages` | Shows pages of a Word document or a PDF as pictures, up to 6 at a time, so the assistant can see how they will print. It saves nothing |

The checks and the converters are the same as on the command line. Some notes name options of the command, and those work only in a terminal.

## What it doesn't do

- It never replaces a file. If the PDF is already there, it says so.
- It never downloads anything, f-office included.
- It takes full paths only, and stays out of hidden files and folders in your home folder and out of `~/Library` (on Windows, `AppData`). iCloud Drive is the one exception: its folder is inside `~/Library`, and docpdf can use it, but not the iCloud folders of other apps, such as Pages. Most other cloud folders on a Mac are in `~/Library` too, so copy a document from there to iCloud Drive or your Documents folder first.
- On Windows it doesn't open network paths that start with `\\`.

The app sends what the tools answer to the model it uses: the PDF's path, the findings, which can quote the document, and the pictures of its pages. If that model runs on somebody else's servers, they get those too.

Whether the assistant really sees the pictures depends on the app and the model. In Osaurus 1.0.25 a model that can read pictures sees them in the chat window, but not when an agent is run from outside the app. A model that didn't get them may describe a page it never saw. If it matters, open the PDF yourself.

One document is converted at a time, and the others wait. If the app cancels a call, the conversion stops.
