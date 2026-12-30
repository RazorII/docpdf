# Security

Please report a security problem privately, not in a public issue: open the repository's **Security** tab and choose **Report a vulnerability**. Only the maintainer sees the report, and you'll get a reply there.

docpdf runs on your own machine and sends nothing anywhere (see [PRIVACY.md](PRIVACY.md)), so the things worth reporting are a document that makes docpdf, LibreOffice or f-office do something it shouldn't, or a problem with the released wheel, the plugin or the download that `docpdf --add-foffice` makes.

Fixes go out as a new release. Each release attaches the wheel `docpdf-X.Y.Z-py3-none-any.whl`, and the release page lists its SHA-256. The same file goes to PyPI. A published release is never edited: GitHub's immutable releases lock its files and its tag, so a fix is always the next version.
