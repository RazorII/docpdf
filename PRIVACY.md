# Privacy

docpdf and its Claude plugin collect no data.

- **docpdf keeps your documents on your machine.** It converts them there, with LibreOffice and, if it's installed or you added it, f-office, and never sends the documents, the PDFs or the check results anywhere. What an app or Claude does with them is below.
- **docpdf sends nothing anywhere.** No telemetry, no analytics, no crash reports, no account.
- **Converting uses no network.** docpdf switches off f-office's own updates and never runs its command that sends reports.
- **The only network traffic is installing.** You download docpdf from [PyPI](https://pypi.org/project/docpdf/), which serves it from `files.pythonhosted.org`, or from [GitHub](https://github.com/RazorII/docpdf), which serves it from `release-assets.githubusercontent.com`. The two packages it needs, [pypdf](https://pypi.org/project/pypdf/) and [pypdfium2](https://pypi.org/project/pypdfium2/), also come from PyPI. If you run `docpdf --add-foffice`, docpdf downloads one file from [f-office's GitHub release](https://github.com/f-hq/f-office/releases) and sends nothing but the request for it. LibreOffice comes from your system's package manager or its own site. The Claude plugin installs none of these. Those services' own privacy policies cover those downloads.
- **An app that uses docpdf's MCP server gets what the server answers:** the PDF's path, the findings, which can quote your document, and pictures of its pages. The app passes them to the model it uses, which may run on somebody else's servers. That app's own privacy policy covers this.
- **Claude itself is covered by Anthropic's privacy policy.** When you use docpdf through Claude, what Claude does with your conversation, including any document you share in it, falls under [Anthropic's privacy policy](https://www.anthropic.com/legal/privacy), not this one.

Questions go to [Discussions](https://github.com/RazorII/docpdf/discussions/categories/q-a).
