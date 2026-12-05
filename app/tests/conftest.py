import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

# UI motion applies its end state at once in tests (paynet/ui/motion.py), so
# assertions about what is on screen do not depend on animation timing.
# Tests that exercise motion itself switch it on explicitly.
os.environ.setdefault("PAYNET_REDUCE_MOTION", "1")
