import unittest
from gitbed.parsers import parse_pads_netlist, parse_orcad_netlist

class TestAdditionalParsers(unittest.TestCase):
    def test_parse_pads_netlist(self):
        pads_content = """!PADS-POWERPCB-V3.0-MILS!
*PART*
U1  SOIC14
R1  0805
CN1 HDR2

*SIGNAL* STATUS_LED
U1.7 R1.2 CN1.1

*SIGNAL* UART_TX
U1.3 CN1.2

*END*
"""
        diffs = parse_pads_netlist(pads_content)

        # We expect 2 signals
        self.assertEqual(len(diffs), 2)

        # Verify STATUS_LED
        status_led = next(d for d in diffs if d["signal_name"] == "STATUS_LED")
        self.assertEqual(status_led["primary_component"], "U1")
        self.assertEqual(status_led["new_pin"], "P7")
        self.assertEqual(status_led["change_type"], "PADS_NETLIST_SYNC")
        self.assertEqual(len(status_led["connected_nodes"]), 3)

        # Verify UART_TX
        uart_tx = next(d for d in diffs if d["signal_name"] == "UART_TX")
        self.assertEqual(uart_tx["primary_component"], "U1")
        self.assertEqual(uart_tx["new_pin"], "P3")

        # Test ignoring VCC/GND
        pads_vcc = "*SIGNAL* VCC\nU1.1 R1.1\n"
        vcc_diffs = parse_pads_netlist(pads_vcc)
        self.assertEqual(len(vcc_diffs), 0)

    def test_parse_orcad_netlist(self):
        orcad_content = """$PACKAGES
U1  !SOIC14 ;
R1  !0805 ;
J1  !HDR2 ;
$NETS
STATUS_LED; U1.7 R1.2 J1.1
UART_TX; U1.3 J1.2
VCC; U1.1 R1.1
"""
        diffs = parse_orcad_netlist(orcad_content)

        self.assertEqual(len(diffs), 2)

        # Verify STATUS_LED
        status_led = next(d for d in diffs if d["signal_name"] == "STATUS_LED")
        self.assertEqual(status_led["primary_component"], "U1")
        self.assertEqual(status_led["new_pin"], "P7")
        self.assertEqual(status_led["change_type"], "ORCAD_NETLIST_SYNC")

        # Verify UART_TX
        uart_tx = next(d for d in diffs if d["signal_name"] == "UART_TX")
        self.assertEqual(uart_tx["primary_component"], "U1")
        self.assertEqual(uart_tx["new_pin"], "P3")

        # Ensure VCC was ignored
        vcc_found = any(d["signal_name"] == "VCC" for d in diffs)
        self.assertFalse(vcc_found)
