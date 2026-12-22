#!/usr/bin/env python3
"""Run a list of load stages against a running stack (see stack.py) and mark them in stages.csv.

  scenario.py RUN_DIR "name:qps:dash:ws:seconds" ...
e.g. scenario.py run1 ramp50:50:0:0:45 ramp100:100:0:0:45
Special stage prefix 'act:' runs a stack.py action: act:upstream-stop, act:upstream-start, act:restart-app
"""

import subprocess
import sys
import time
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
STACK = os.path.join(HERE, "stack.py")
run = sys.argv[1]
for st in sys.argv[2:]:
    if st.startswith("act:"):
        act = st[4:]
        if act.startswith("upstream-"):
            subprocess.run([PY, STACK, "upstream", run, act.split("-")[1]])
        elif act == "restart-app":
            subprocess.run([PY, STACK, "restart-app", run])
        elif act.startswith("sleep"):
            time.sleep(float(act[5:]))
        continue
    name, qps, dash, ws, secs = st.split(":")
    subprocess.run([PY, STACK, "mark", run, name])
    subprocess.run(
        [PY, STACK, "ctl", run, f"qps={float(qps)}", f"dash_clients={dash}", f"ws_clients={ws}"]
    )
    time.sleep(float(secs))
subprocess.run([PY, STACK, "mark", run, "scenario_end"])
