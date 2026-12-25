# Privacy

docpdf and its Claude plugin collect no data.

- **Your documents stay on your machine.** docpdf converts them there, with LibreOffice and, if it's installed or you added it, f-office. The documents, the PDFs and the check results never leave it.
- **docpdf sends nothing anywhere.** No telemetry, no analytics, no crash reports, no account.
- **Converting uses no network.** docpdf switches off f-office's own updates and never runs its command that sends reports.
- **The only network traffic is installing.** You download docpdf from [GitHub](https://github.com/RazorII/docpdf), which serves the file from `release-assets.githubusercontent.com`, and its one dependency, pypdf, from [PyPI](https://pypi.org/project/pypdf/), which serves it from `files.pythonhosted.org`. If you run `docpdf --add-foffice`, docpdf downloads one file from [f-office's GitHub release](https://github.com/f-hq/f-office/releases) and sends nothing but the request for it. LibreOffice comes from your system's package manager or its own site. The Claude plugin installs none of these. Those services' own privacy policies cover those downloads.
- **Claude itself is covered by Anthropic's privacy policy.** When you use docpdf through Claude, what Claude does with your conversation, including any document you share in it, falls under [Anthropic's privacy policy](https://www.anthropic.com/legal/privacy), not this one.

Questions go to [Discussions](https://github.com/RazorII/docpdf/discussions/categories/q-a).
