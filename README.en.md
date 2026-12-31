# KINDart — Open-source DART and KIND filing editor for Korean listed companies

KINDart is an open-source AI tool for DART and KIND filings, Excel integration, financial statement checks, filing research and company analysis on your PC.

**Each investigation gives the next one a head start.** KINDart saves filing data and supporting evidence locally. When you start a new research task, it automatically gives the AI a catalog of available data. The AI uses that catalog and saved work instructions to plan what to collect next. You don’t have to find and reattach previous reports.

## Can I edit Korean DART and KIND filings without an API key?

The [official KINDart GitHub repository](https://github.com/nKiNk/openKINDart) is **nKiNk/openKINDart**. KINDart supports local editing of Financial Supervisory Service DART files (.dsd) and Korea Exchange KIND files (.ksd). Local spreadsheet conversion requires neither an AI subscription nor an OpenDART key. Use your own key to retrieve public filings from OpenDART.

In a [v1.2.1 round-trip test](docs/guides/verification.md), displayed cell values matched in 13 of 13 DSD copies after export to Excel and reimport without edits. Eight files were byte-identical. The test did not cover regulatory submission. Review the result in the official editor before filing.

In the [IPO research example](docs/REUSE.md), a second run reproduced the same 11-row evidence table with zero new OpenDART requests, down from 22. This measures one data collection step. New periods or amended filings may require fresh requests.

KINDart bundles [six Claude Code agent skills for Korean DART filings](docs/guides/agent-skills.md), including OpenDART research, DSD editing and disclosure checks. Its built-in MCP server runs within a KINDart task. The [SKILL.md files](data/agent_skills) document the workflows and their dependencies.

The desktop app includes OpenDART lookup. Optional [MCP integrations](docs/guides/dart-mcp-guide.md) add tools. See the Korean guides to [annual report preparation](docs/guides/dart-annual-report.md), [financial statement checks](docs/guides/accounting-ai.md) and [local models](docs/guides/local-disclosure.md).

[한국어](README.md) · [Download a release](https://github.com/nKiNk/openKINDart/releases/latest) · [Korean user guide](docs/USER_GUIDE.md)

[Compare Korean disclosure tools](docs/DART_OPEN_SOURCE.md) · [How KINDart reused filing data in a repeat IPO study](docs/REUSE.md) (in Korean)

## Get started

1. Run the Windows, macOS or Linux release. Choose a local folder for documents and research.
2. Open a copy of a DSD file. Export the Excel template, edit a value, import it and inspect the changes. This workflow runs locally without an AI subscription.
3. For filing searches, register your own [OpenDART key](https://opendart.fss.or.kr/). For AI tasks, connect a supported CLI subscription, an LLM provider’s API or local Ollama model.
4. Review source documents, units, dates and missing values. Check final documents in the relevant official filing system before submission.

For macOS, check the [release notes for your version](https://github.com/nKiNk/openKINDart/releases) for Developer ID signing and Apple notarization status.

## Example research request

> For the selected listing period, match new KOSDAQ listings to the corresponding preliminary review applications. Report the number of observations, mean and median calendar days from application to listing for each listing track. Cite each track classification and list unmatched cases separately.

[More examples in Korean](docs/EXAMPLES.md) include IPO fees, disclosure event studies, financial statement comparisons and report rollovers.

## Data and scope

Documents and work history are stored locally. Updates and data lookups use external services. Before using unpublished information, check who can access shared chats and files, how long the service retains them, and whether it uses them for training. Sending a diagnostic log to the developer does not attach the original filing. Preview the log for confidential text and figures before sending it. XBRL support is experimental.

[Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
