"""Double-click this file to open the Reticle Overlay app (no console window)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import reticle_app

reticle_app.main()
