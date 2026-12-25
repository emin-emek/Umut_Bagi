import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

# Testler bu özellikleri gerektiğinde kendileri açar; Paycell'in test sunucusuna istek gitmez
os.environ["DEMO_SHOP_ENABLED"] = "false"
os.environ["PAYCELL_TEST_ENABLED"] = "false"
os.environ["SMS_DEMO_ENABLED"] = "false"
