"""Best-effort GUI diagnostics independent from individual FQC test runs.

The watchdog thread never calls Tk: Tk widget access is confined to the GUI thread.
"""
import datetime as dt
import logging
import threading
import time
from pathlib import Path


class GuiDiagnostics:
    def __init__(self, directory, threshold=12.0, clock=time.monotonic):
        Path(directory).mkdir(parents=True, exist_ok=True)
        self.logger = logging.getLogger('fqc.gui')
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False
        for handler in self.logger.handlers[:]:
            handler.close()
            self.logger.removeHandler(handler)
        filepath = Path(directory) / ('gui_' + dt.datetime.now().strftime('%Y%m%d') + '.log')
        handler = logging.FileHandler(filepath, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        self.logger.addHandler(handler)
        self.path = filepath
        self.threshold = threshold
        self.clock = clock
        self.last_pulse = clock()
        self.alerted = False
        self.closed = False
        self._lock = threading.Lock()
        self.log('GUI_DIAGNOSTICS_START version=V1.0.13')

    def log(self, event, **fields):
        arguments = ' '.join(f'{key}={str(value)!r}' for key, value in fields.items())
        self.logger.info('%s %s', event, arguments)

    def pulse(self):
        with self._lock:
            recovered = self.alerted
            self.last_pulse = self.clock()
            self.alerted = False
        if recovered:
            self.log('GUI_RECOVERED')

    def check_once(self):
        with self._lock:
            duration = self.clock() - self.last_pulse
            if self.closed or self.alerted or duration < self.threshold:
                return False
            self.alerted = True
        self.logger.warning('GUI_UNRESPONSIVE heartbeat_age=%.1fs (no Tk call from watchdog)', duration)
        return True

    def start(self):
        def monitor():
            while True:
                time.sleep(2)
                with self._lock:
                    if self.closed:
                        return
                self.check_once()
        threading.Thread(target=monitor, name='FQC-GUI-Watchdog', daemon=True).start()

    def shutdown(self):
        with self._lock:
            self.closed = True
        self.log('GUI_DIAGNOSTICS_STOP')
