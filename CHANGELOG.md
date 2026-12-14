# V1.0.1 — 2026-12-14
- Fix missing homepage challenge/session establishment before status read.
- Add sanitized HTTP diagnostics and real local HTTP regression server; no automatic POST retry.
- Windows Ethernet PASS verified in V1.0.0 field record; physical DUT login fix pending.

# V1.0.0 — 2026-12-14
- Initial OPH-4941-specific FQC implementation, using the GRG-4361 workflow design and its GUI watchdog module; router-specific code removed.
- HTTP Basic Auth and session; strict 21/14-field parsing and mapping checks; guarded shutdown POST with fresh CSRF and two-page verification; manual hardware prompts.
- Ethernet route, physical Ethernet, numeric 100 Mbps checks; both LTE field variants; record-only SIM evidence.
- Battery limits, four PSE outputs, AC-to-RMDU switching, mandatory final battery verification; optional outage/RMDU PSE checks default off.
- Summary/Detail XLSX + cumulative master, independent Battery ON/Shutdown snapshots, settings history, repair of pending records as ERROR, identity protection, non-release engineering sample mode.
- Regression iteration: added safe cancellation when battery may be enabled, numeric network checks, final recheck, record recovery. See QA report for executed tests and limitations.
