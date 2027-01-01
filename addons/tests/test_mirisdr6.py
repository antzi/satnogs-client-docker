"""No-hardware check in a candidate image, with no USB passed to it."""
import os
from pathlib import Path
import re
import subprocess
import unittest


@unittest.skipUnless(os.environ.get("SATNOGS_MIRISDR6_INTEGRATION"),
                     "requires the built candidate image")
class MiriBackendTests(unittest.TestCase):
    def test_driver_registration_and_independent_dependencies(self):
        info = subprocess.check_output(["SoapySDRUtil", "--info"], text=True)
        factories = re.search(r"Available factories\.\.\. (.*)", info)
        self.assertIsNotNone(factories)
        found = set(factories[1].split(", "))
        self.assertIn("mirisdr", found)
        sdk = os.environ.get("SATNOGS_EXPECT_SDRPLAY", "0") == "1"
        self.assertEqual("sdrplay" in found, sdk)
        modules = list(Path("/usr/lib").glob("*/SoapySDR/modules0.8/libmirisdrSupport.so"))
        self.assertEqual(len(modules), 1)
        dependencies = subprocess.check_output(["ldd", str(modules[0])], text=True)
        self.assertNotIn("not found", dependencies)
        self.assertNotIn("libmirisdr.so", dependencies)
        self.assertNotIn("libsdrplay_api", dependencies)

    def test_no_receiver_and_no_vendor_service_for_mirisdr(self):
        import SoapySDR
        found = SoapySDR.Device.enumerate({"driver": "mirisdr", "probe_serial": "false"})
        self.assertEqual(len(found), 0, "run without USB devices bound")
        env = dict(os.environ, SATNOGS_SOAPY_RX_DEVICE="driver=mirisdr,probe_serial=false,rom_on_close=true")
        subprocess.run(["sdrplay.sh", "/bin/true"], env=env, check=True, timeout=5)
        names = [p.read_text().strip() for p in Path("/proc").glob("[0-9]*/comm")
                 if p.exists()]
        self.assertNotIn("sdrplay_apiServ", names)
