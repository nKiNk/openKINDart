# KINDart — Korean corporate disclosure and OpenDART research

KINDart is an open-source desktop tool for disclosure teams, accountants and financial analysts working with Korean filings. It supports DART editor documents (.dsd), Korea Exchange KIND forms (.ksd), spreadsheet round trips and AI-assisted research.

[한국어](README.md) · [Download a release](https://github.com/nKiNk/openKINDart/releases/latest) · [Korean user guide](docs/USER_GUIDE.md)

## Get started

1. Run the Windows, macOS or Linux release. Choose a local folder for documents and research.
2. Open a copy of a DSD file. Export the Excel template, edit a value, import it and inspect the changes. This workflow runs locally without an AI subscription.
3. For filing searches, register your own [OpenDART key](https://opendart.fss.or.kr/). For AI tasks, connect a supported CLI subscription, provider API or local Ollama model.
4. Review source documents, units, dates and missing values. Check final documents in the relevant official filing system before submission.

## Example research request

> For the selected listing period, match new KOSDAQ listings to the corresponding preliminary review applications. Report the number of observations, mean and median calendar days from application to listing for each listing track. Cite each track classification and list unmatched cases separately.

[More examples in Korean](docs/EXAMPLES.md) include IPO fees, disclosure event studies, financial statement comparisons and report rollovers.

## Data and scope

Documents and work history are stored locally. Updates and data lookups use external services. Remote AI providers and external tools may receive instructions and materials needed for the task. Check the contents of any log before sending it. XBRL support is experimental.

[Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
