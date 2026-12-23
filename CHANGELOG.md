## V1.0.17 — 2026-12-23
- Fix Python 3.11 SyntaxError in boot-probe ping f-string. Existing regex and behavior unchanged.
- Enforce Python 3.11 release gate and compile all application/test/spec files before regression.
- Preserve V1.0.16 DUT flow, GUI, sampling, persistent records and settings.

## V1.0.16 — 2026-12-23
- Company sampling quantity lookup with arrows, manual override validation and QA confirmation, per-PO/Lot locked plan and persisted sample progress.
- Prevent duplicate count and identity collisions; retain fail evidence, invalid attempts and old records; no lot Ac/Re disposition.
- Selected tabs, corporate icon, scrollable Production Data and new lot summary workbook. Original engine and web client unchanged.

## V1.0.15 — 2026-12-22
- Read-only boot readiness before Step 01: valid Ethernet route/link, diagnostic Ping, fresh authenticated System and MPS reads, two consecutive matching identities.
- Retry after 3 s; startup deadline 120 s; on timeout ERROR/HOLD with all formal items SKIP. STOP works while waiting. No early controls or new acceptance limits.
- Keep 12 stages, GUI layout, Excel column structure, production settings and all existing safety controls. Record readiness progress and elapsed time in snapshots and logs.

## V1.0.14
- Recognize field response SIM not inserted as Not Detected instead of Unknown; both remain FAIL. No other functional changes.
- Preserve layout, web requests, power flow, reporting, limits and historical records.

## V1.0.13
- Require positive existing LTE and SIM detection; any other status fails release, while safe independent stages and guarded shutdown continue.
- Add text-preserved LTE IMEI and SIM ID (ICCID) to Summary, Detail Identity, Master; rebuild historical Master without changing historical test outcomes.
- No changes to network/GNSS judgment, web reads, delays, thresholds or power control.

## V1.0.12
- Bounded read-only Ping/session/login/identity/status refresh recovery on stale action or HTTP 401/read failures. Fresh two-sample criteria, STOP and single shutdown POST retained.
- Recovery settings migrate from prior config without changing limits. Recovery diagnostics and GUI status.

## V1.0.11
- Report cleanup: omit Test ID/MO/BOM/Customer, PO retained; UUID internal. New timing, judged PSE and battery measurement columns; Battery SN (BMSID).
- Preserve legacy JSON and deduplication; rebuild master only, no historical verdict changes.
- Compact overview, shorter safety prompts, unambiguous Battery Power OFF and PSE state.
- Check released door using existing late BMSID sample. LTE/SIM record-only, no extra LTE wait, no PSE 10-minute hold; existing limits and safety gates unchanged.

## V1.0.5
- BMSID readiness polling, 30 s nominal maximum, continue after FAIL.
- Use current MPS for OFF and final OFF; preserve external/source safety gates; no post-shutdown Battery telemetry reads.
- Continue independent stages on normal FAIL. Mark blocked dependent stages SKIP, maintain no-release policy and STOP.
- Show expected/actual/counts on UI and in Excel; preserve historical record compatibility.
- Field confirmation V1.0.4 shutdown and AC-to-RMDU passed; SOC99% FAIL and one BMSID empty run.
 
## V1.0.4
- Allow verified user-confirmed dynamic Adapter/Battery source selection during Battery ON; preserve identity and all four presence guards.
- Record full shutdown precheck MPS, specific missing presence condition, POST attempted/response, and separate Battery OFF verification.
- After OFF, require normal adapter priority before removing AC. Preserve one POST, 10 s wait, read-only retries and all other judgments.
- Real DUT confirmation still required; V1.0.2 HTTP 302 without OFF was not conclusively explained by V1.0.3 field run.

## V1.0.3
- Shutdown form POST uses browser same-origin context; captures sanitized POST/redirect diagnostics and reloads only the expected Battery page.
- Verify both pages after default 10 seconds; up to 10 additional read-only retries, no second POST, unchanged strict OFF criteria.
- Production Data: Operator, Approved FW, Username, Password; admin/admin defaults. PO only on FQC Test. MCU FW record-only; old TXT accepted, legacy master columns retained.
- Physical DUT retest required to confirm suspected request-context fix.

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

## V1.0.2 — guided operator workflow
- Main page retains PO, SN, MAC and DUT IP; other production fields, login and fixture confirmation are in Production Data. Shared PO, no stored password.
- Dedicated high-visibility action panel, step progress, action-specific buttons, live read attempts; final status no longer replaced by a long path. Prompt and acknowledgment events are timestamped.
- Battery ON: 11 reads with ten one-second waits, then one explicit recheck opportunity before final FAIL/ERROR. No control or AC removal if battery state is unverified. Door and AC checks show live feedback. Shutdown timing, safety guards and specification limits are unchanged.
- V1.0.1 field record confirmed successful login and 100 Mbps. Actual battery remained NO after the first poll; physical cause unknown. PSE values 28/1/0/1 W failed the approved spec; sample SN remained 12 characters. No relaxed acceptance rules.

## V1.0.6
- Items 1–8 retained; item 9 Solar removal, item 10 AC removal, item 11 automatic Battery Shutdown, item 12 final SN/MAC.
- Solar / Adapter / Battery Power NO are the respective functional judgments. RMDU stays present; no Efuse switching judgment after item 8.
- Keep one guarded POST, fresh identity, RMDU/Battery presence, default 10 s OFF wait and bounded read-only retries.
- Ordinary failures continue; fresh removal and shutdown preconditions prevent commands/prompts when unsafe. Final identity independent of earlier FAIL.
- Same GUI layout, updated steps/prompts and historical report compatibility. Legacy RMDU PSE setting is ignored.

## V1.0.7
- Compact left/right FQC dashboard inspired by the supplied user-owned production-flow reference; 12 stage rows with status background and selectable Expected/Actual details.
- Functional result, release HOLD/PASS, official record result, Battery OFF readback and progress displayed independently. Ordinary FAIL still continues; STOP/SKIP do not inflate completed progress.
- No change to Engine, WebClient, approved thresholds, identity/safety gates, record schema, or operator sequence. Version alignment and dashboard tests updated.

## V1.0.8
- Check BMSID at item 10 after AC removal, before Battery Shutdown. Item 8 checks numeric data without BMSID waiting.
- Operator timeout becomes reminder; keep original action and confirmation active until acknowledgment or explicit STOP.
- Expand Current Action on the right; reset instruction scroll position. Keep canonical report stage names and 12-step sequence.
- Ordinary FAIL continues; preserve safety guards and official release HOLD.

## V1.0.9
- Change default SOC minimum from 45% to 40% (inclusive). Upper bound remains strictly below 50%.
- Preserve saved station settings and historical records. Update the SOC minimum manually and save when upgrading existing stations.
- Align all versioned build files; no changes to other acceptance limits, test flow or web controls.

## V1.0.10
- Production Data: inclusive SN/MAC start/end range checks, TXT import and record traceability; no MAC jump restriction. Reject wrong-lot DUT before physical/control actions. Engineering mode can omit all ranges, never release PASS.
- Read Door OPEN automatically; auto-detect Battery ON, Door Close, Solar Removal and AC Removal using fresh transition and two stable samples. Enter/button backup; reminder persists; ordinary FAIL continues when safe.
- Settings: adjustable SOH minimum, default 100%; SOC default 40% to below 50%.
- Item 11 verifies RMDU-only PSE1/2 YES, PSE3/4 NO after MPS Battery OFF. Keep existing shutdown guard and one-POST limit.
- GUI keyboard focus, live action guidance and regression coverage expanded.
