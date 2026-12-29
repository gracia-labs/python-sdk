"""One command: export, check alignment, make the demo. Usage: python run.py scene.mint"""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).parent
scene = sys.argv[1]
for step in (["export_dataset.py", scene, "--out", "data", "--cameras", "36", "--fps", "1", "--size", "256"],
             ["check_alignment.py", "data"],
             ["make_demo.py", "data"]):
    subprocess.run([sys.executable, str(here / step[0]), *step[1:]], check=True)
