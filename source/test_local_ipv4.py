import ctypes as C
import unittest
from local_ipv4 import Adapter, Unicast, extract, choose, candidates


class LocalAddressTests(unittest.TestCase):
    def test_auto_single_private_only(self):
        pairs=[("127.0.0.1",8),("8.8.8.8",24),("169.254.5.6",16),("172.32.0.1",16),
               ("192.168.50.20",24),("192.168.50.20",24),("fe80::1",64),("10.12.0.2",0)]
        self.assertEqual(candidates(pairs),[("192.168.50.20",24)])
        self.assertEqual(choose(pairs,""),"192.168.50.20")
        self.assertIsNone(choose(pairs,"192.168.50.20"))
        self.assertIsNone(choose([],"192.168.50.10"))

    def test_match_most_specific_and_never_guess_ties(self):
        adapters=[("10.0.1.3",8),("10.1.2.3",24),("192.168.0.7",24)]
        self.assertIsNone(choose(adapters,""))
        self.assertEqual(choose(adapters,"10.1.2.5"),"10.1.2.3")
        self.assertEqual(choose(adapters,"192.168.0.1"),"192.168.0.7")
        self.assertIsNone(choose(adapters,"172.16.10.1"))
        self.assertIsNone(choose(adapters+[("192.168.0.8",24)],"192.168.0.1"))

    def test_network_change_preserves_manual_choice_and_never_assumes_reachability(self):
        from local_ipv4 import hint
        home=[("192.168.0.70",23)]
        self.assertIsNone(hint(home,"192.168.0.70","192.168.1.100"))
        self.assertIsNone(hint(home,"192.168.0.70","192.16"))
        self.assertIn("重复",hint(home,"","192.168.0.70"))
        self.assertIn("同一网段",hint(home,"192.168.0.70","192.168.50.10"))
        self.assertIn("自动识别",hint(home,"192.168.50.20","192.168.50.10"))
        self.assertIn("未识别",hint([],"","192.168.50.10"))
        self.assertIsNone(hint(home+[("10.0.1.7",24)],"","10.0.1.8"))

    def test_native_structure_filters_offline_virtual_and_duplicate(self):
        addr=C.create_string_buffer(bytes([2,0,0,0,172,16,88,7])+bytes(8))
        item=Unicast()
        item.address.address=C.addressof(addr)
        item.address.length=16
        item.dad=4
        item.prefix=22
        card=Adapter();card.unicast=C.pointer(item);card.status=1;card.kind=71
        self.assertEqual(extract(C.pointer(card)),[("172.16.88.7",22)])
        card.friendly="vEthernet (Default Switch)"
        self.assertEqual(extract(C.pointer(card)),[])
        card.friendly="Wi-Fi";card.status=2
        self.assertEqual(extract(C.pointer(card)),[])
        card.status=1;item.dad=2
        self.assertEqual(extract(C.pointer(card)),[])
        if C.sizeof(C.c_void_p)==8:
            self.assertEqual(Adapter.kind.offset,100)
            self.assertEqual(Unicast.prefix.offset,56)
