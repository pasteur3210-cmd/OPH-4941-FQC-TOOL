# OPH-4941 FQC Test Tool V1.0.1
Engineering verification release — not yet approved for production release.

## Build on GitHub (Windows EXE)
Use a private repository. Extract the clean upload ZIP into the repository root (including the hidden `.github` directory). Commit and push. In Actions, select **Build OPH4941 FQC Windows**. The workflow installs requirements, compiles, runs pytest and the release structure gate, then builds `OPH4941_FQC_V1.0.1.exe` with PyInstaller. Download the artifact from the successful workflow. No Python is required on the factory PC. Windows EXE build and physical DUT operation are not verified in the delivery environment.

For source testing: `python -m pip install -r requirements.txt`, `python -m pytest -q`, `python main.py`. `python tests/gui_smoke.py` requires a graphical desktop and uses a simulated DUT; on Linux use `xvfb-run -a python tests/gui_smoke.py`.

## Operation (approved fixture only)
1. Direct PC RJ45 to DUT; no switch. PC IPv4 in DUT subnet, not 192.168.1.1. Use the approved power supplies and loads; confirm supply capacity with RD. Start with AC/RMDU/Solar connected, battery OFF and four approved loads connected. Do not apply excessive voltage or exceed fixture/device ratings.
2. Enter PO/MO/BOM, Operator, approved main and MCU FW, DUT address, login, label SN/MAC. Import Production TXT is optional; replace example values. Credentials are entered per session, not saved to record files. Current sample has a temporary SN; select **Engineering sample mode** to exercise the flow, never for production release.
3. Settings: QA/engineering may set battery and PSE limits and waiting times; Restore Default then Save Settings to persist. Settings are locked during tests. Optional RMDU PSE and adapter-outage rules default OFF until approved. No password-based Settings role lock yet.
4. Start FQC Test. The tool checks the Windows adapter route/speed, system identity and version, then initial MPS and four outputs. Follow the prompts: enable battery; release door switch; press/hold door switch; release and confirm Shutdown; remove AC only after successful Shutdown verification. Continue acknowledges the hardware action, not PASS. Shutdown POST is the sole allowed control. The program waits 10 s by default and checks both Web pages; it checks again after AC removal. A failure at safety preconditions blocks later actions.
5. Final results are stored in `records` beside the EXE. Each test has two XLSX files, result JSON, settings snapshot, and logs. Master accumulates completed tests, including failed/retest attempts. Close open Excel files if a write fails; use Test Records > Repair Records / Rebuild Master to recover as ERROR; retest required. Do not edit or remove result JSON files. Run a single program instance per records directory.
6. Stop does not issue an additional control command. If battery disable is unverified, keep external power connected, have an engineer restore the safe state and confirm it manually. Do not continue removing AC or release the DUT based on an aborted/error result.

## Known validation gaps
- Full Windows EXE build, Windows CIM query implementation, DUT HTTP auth/session/POST, actual 10 s wait and all four loaded ports require onsite validation. V1.0.0 field record confirms automated Windows route/speed PASS. V1.0.1 login is tested against a local HTTP server, not the physical DUT.
- Installed LTE screenshot uses legacy `LTE Module (usb0) = Connected`; newer HTML uses IMEI. No SIM ICCID in legacy screenshot; report Unknown instead of inferring presence from GNSS or IPv4. LTE/SIM is record-only pending formal BOM and live installed sample. No LTE activation.
- No approved SN/MAC range or allocation count provided: no range enforcement in V1.0.1; exact scan match, SN format, MAC format and identity collision checks implemented. Production TXT is simplified and no active-lot persistence across restart. No settings access control or multi-process record lock; use authorized operator/single instance.
- Pack upper limit 54150 mV is user-specified, differs from Datasheet 54000 mV. Four 30–40 W outputs total 120–160 W, versus stated adapter 120 W. Confirm approved fixture and limits before MP. Program reads Web telemetry, does not apply voltage, test switch time, prove physical load or perform throughput measurement.
- No GNSS fix or LTE registration required. Optional parameters not approved remain RECORD only. Other system fields with unsupported JavaScript are recorded as UNKNOWN/UNPARSED.

## V1.0.1 login correction
The client obtains the Basic challenge and session cookie on /home.htm before accessing /status.htm. HTTP trace records only path, status and cookie/challenge presence; no credentials, tokens or cookie values. If home returns 401, verify credentials and DUT session policy. If status returns 401 after home success, send records for analysis. Enter exact approved FW including hyphens.
