import unittest
import mac
from client import Client
from dhcp import DHCPServer
from dns import DNSServer
from hub import Hub
from network_frame import TransmissionType
from remote_access_point import RemoteAccessPoint
from router import Router
from simulator import NetworkSimulator
from switch import Switch


def _build_5pc_2switch_1router_simulation():
    """5 PC, 2 Switch, 1 Router topolojisini testler icin izole sekilde kurar."""
    router0 = Router("Router0", port_count=4)
    switch0 = Switch("Switch0", port_count=8)
    switch1 = Switch("Switch1", port_count=8)

    pc0 = Client("PC0")
    pc1 = Client("PC1")
    pc2 = Client("PC2")
    pc3 = Client("PC3")
    pc4 = Client("PC4")

    all_devices = [router0, switch0, switch1, pc0, pc1, pc2, pc3, pc4]

    router0.configure_interface("eth0", "192.168.1.1", "255.255.255.0", dns_server_address="192.168.1.1")
    router0.configure_interface("eth1", "192.168.2.1", "255.255.255.0", dns_server_address="192.168.2.1")
    router0.enable_dhcp("eth0", start_ip="192.168.1.10", end_ip="192.168.1.50", dns_server_ip="192.168.1.1")
    router0.enable_dhcp("eth1", start_ip="192.168.2.10", end_ip="192.168.2.50", dns_server_ip="192.168.2.1")
    router0.enable_dns()

    def start_dhcp_clients():
        for client in (pc0, pc1, pc2, pc3, pc4):
            client.dhcp_discover()

    sim = NetworkSimulator(devices=all_devices, on_start=start_dhcp_clients)

    router0.connect_to(switch0, interface_type="ETHERNET", auto_dhcp=False)
    pc0.connect_to(switch0, interface_type="ETHERNET", auto_dhcp=False)
    pc1.connect_to(switch0, interface_type="ETHERNET", auto_dhcp=False)
    pc2.connect_to(switch0, interface_type="ETHERNET", auto_dhcp=False)

    router0.connect_to(switch1, interface_type="ETHERNET", auto_dhcp=False)
    pc3.connect_to(switch1, interface_type="ETHERNET", auto_dhcp=False)
    pc4.connect_to(switch1, interface_type="ETHERNET", auto_dhcp=False)

    def _sync_dns_records():
        if router0.dns_service is None:
            return
        for pc in (pc0, pc1, pc2, pc3, pc4):
            ip = pc.get_interface("eth0").ip_address
            if ip:
                router0.dns_service.add_record(f"{pc.name.lower()}.local", ip)

    def scenario_lan_unicast():
        _sync_dns_records()
        pc1_ip = pc1.get_interface("eth0").ip_address
        if pc1_ip:
            pc0.send_unicast(pc1_ip, "Merhaba PC1! (LAN1 Unicast)")

    def scenario_dns_and_cross_subnet_unicast():
        _sync_dns_records()
        pc0.send_unicast("pc3.local", "Merhaba PC3! (DNS + Router Unicast)")

    def scenario_multicast():
        pc1.join_multicast_group("239.1.1.1")
        pc0.send_multicast("239.1.1.1", "Multicast Grup Verisi (239.1.1.1)")

    def scenario_broadcast():
        pc0.send_broadcast("LAN1 Genel Broadcast Duyurusu")

    scenarios = [
        ("LAN Ici Unicast ve ARP (PC0 -> PC1)", scenario_lan_unicast),
        ("DNS Cozumleme + Router Uzerinden Unicast (PC0 -> pc3.local)", scenario_dns_and_cross_subnet_unicast),
        ("IGMP Grup Katilimi + Switch Multicast (PC0 -> 239.1.1.1)", scenario_multicast),
        ("Broadcast Iletim ve Router Izolasyonu (PC0 -> 255.255.255.255)", scenario_broadcast),
    ]

    devices_map = {
        "router0": router0,
        "switch0": switch0,
        "switch1": switch1,
        "pc0": pc0,
        "pc1": pc1,
        "pc2": pc2,
        "pc3": pc3,
        "pc4": pc4,
    }
    return sim, scenarios, devices_map


class TestOSISimulation(unittest.TestCase):
    def test_hub_repeats_to_all_other_ports(self):
        hub = Hub("HubTest", port_count=4)
        pc0 = Client("PC0")
        pc1 = Client("PC1")
        pc2 = Client("PC2")

        pc0.configure_static("10.0.0.1", "255.255.255.0")
        pc1.configure_static("10.0.0.2", "255.255.255.0")
        pc2.configure_static("10.0.0.3", "255.255.255.0")

        sim = NetworkSimulator([hub, pc0, pc1, pc2])
        pc0.connect_to(hub, "ETHERNET")
        pc1.connect_to(hub, "ETHERNET")
        pc2.connect_to(hub, "ETHERNET")

        pc0.send_raw_frame(pc1.get_interface("eth0").mac_address, "hello-hub")
        sim.run()

        self.assertEqual(pc1.received_packets, ["hello-hub"])
        self.assertEqual(pc2.received_packets, [])
        hub_forward_targets = [
            ev.dst_device for ev in sim.event_history if ev.src_device is hub
        ]
        self.assertIn(pc1, hub_forward_targets)
        self.assertIn(pc2, hub_forward_targets)

    def test_switch_learns_mac_and_forwards_unicast_selectively(self):
        sw = Switch("SwitchTest", port_count=4)
        pc0 = Client("PC0")
        pc1 = Client("PC1")
        pc2 = Client("PC2")

        for idx, pc in enumerate((pc0, pc1, pc2), start=1):
            pc.configure_static(f"10.0.0.{idx}", "255.255.255.0")
            pc.connect_to(sw, "ETHERNET")

        sim = NetworkSimulator([sw, pc0, pc1, pc2])

        pc1.send_raw_frame(mac.BROADCAST_MAC, "announce-pc1")
        sim.run()
        sim.event_history.clear()

        pc0.send_raw_frame(pc1.get_interface("eth0").mac_address, "secret-to-pc1")
        sim.run()

        self.assertIn("secret-to-pc1", pc1.received_packets)
        sw_targets = [ev.dst_device for ev in sim.event_history if ev.src_device is sw]
        self.assertEqual(sw_targets, [pc1])

    def test_remote_access_point_bridges_wlan_and_ethernet(self):
        ap = RemoteAccessPoint("AP0", ssid="TestWiFi")
        wired = Client("WiredPC")
        wireless = Client("WirelessPC")

        wired.configure_static("192.168.10.1", "255.255.255.0", interface_name="eth0")
        wireless.configure_static("192.168.10.2", "255.255.255.0", interface_name="wlan0")

        sim = NetworkSimulator([ap, wired, wireless])
        wired.connect_to(ap, "ETHERNET")
        wireless.connect_to(ap)

        self.assertTrue(wireless.get_interface("wlan0").link_up)
        wireless.send_unicast("192.168.10.1", "wifi-to-wired")
        sim.run()

        self.assertEqual(len(wired.received_packets), 1)
        self.assertEqual(wired.received_packets[0].payload, "wifi-to-wired")
        self.assertIn(wireless.get_interface("wlan0").mac_address, ap.associated_clients)

    def test_standalone_dhcp_and_dns_servers(self):
        sw = Switch("SW", port_count=4)
        dhcp = DHCPServer("DHCP", ip_address="10.10.0.2", subnet_mask="255.255.255.0", start_ip="10.10.0.10", end_ip="10.10.0.20", gateway_ip="10.10.0.1", dns_server_ip="10.10.0.3")
        dns = DNSServer("DNS", ip_address="10.10.0.3", subnet_mask="255.255.255.0", records={"srv.local": "10.10.0.10"})
        pc = Client("PC")

        sim = NetworkSimulator([sw, dhcp, dns, pc])
        dhcp.connect_to(sw, "ETHERNET")
        dns.connect_to(sw, "ETHERNET")
        pc.connect_to(sw, "ETHERNET")
        sim.run(max_ticks=20)

        self.assertEqual(pc.get_interface("eth0").ip_address, "10.10.0.10")
        pc.resolve_dns("srv.local")
        sim.run(max_ticks=20)
        self.assertEqual(pc.dns_cache.get("srv.local"), "10.10.0.10")

    def test_first_step_runs_tick_zero(self):
        sim, _, _ = _build_5pc_2switch_1router_simulation()
        self.assertEqual(len(sim.event_history), 0)
        self.assertIsNone(sim.last_tick)

        tick0_events = sim.step()
        self.assertGreater(len(tick0_events), 0)
        self.assertTrue(all(ev.tick == 0 for ev in tick0_events))
        self.assertEqual(sim.last_tick, 0)

        tick1_events = sim.step()
        self.assertGreater(len(tick1_events), 0)
        self.assertTrue(all(ev.tick == 1 for ev in tick1_events))
        self.assertEqual(sim.last_tick, 1)

    def test_offer_from_router_and_switch_forwarding_occur_in_separate_ticks(self):
        sim, _, devices = _build_5pc_2switch_1router_simulation()
        router0 = devices["router0"]
        switch0 = devices["switch0"]

        # Tick 0: PC -> Switch (DISCOVER)
        sim.step()
        # Tick 1: Switch -> Router (DISCOVER)
        sim.step()
        # Tick 2: Router -> Switch (OFFER); Switch bu tick'te OFFER iletmemeli!
        tick2_events = sim.step()
        router_offers_t2 = [
            ev for ev in tick2_events
            if ev.src_device is router0 and ev.dst_device is switch0
            and getattr(getattr(ev.frame.payload, "payload", None), "message_type", None) == "OFFER"
        ]
        switch_offers_t2 = [
            ev for ev in tick2_events
            if ev.src_device is switch0
            and getattr(getattr(ev.frame.payload, "payload", None), "message_type", None) == "OFFER"
        ]
        self.assertGreater(len(router_offers_t2), 0)
        self.assertEqual(len(switch_offers_t2), 0)

        # Tick 3: Switch -> PC'ler (OFFER)
        tick3_events = sim.step()
        switch_offers_t3 = [
            ev for ev in tick3_events
            if ev.src_device is switch0
            and getattr(getattr(ev.frame.payload, "payload", None), "message_type", None) == "OFFER"
        ]
        self.assertGreater(len(switch_offers_t3), 0)

    def test_new_scenario_5_pcs_2_switches_1_router(self):
        sim, scenarios, devices = _build_5pc_2switch_1router_simulation()
        self.assertEqual(len(sim.devices), 8)  # 5 PC + 2 Switch + 1 Router

        sim.run(max_ticks=50)

        pc0 = devices["pc0"]
        pc1 = devices["pc1"]
        pc2 = devices["pc2"]
        pc3 = devices["pc3"]
        pc4 = devices["pc4"]
        router0 = devices["router0"]

        self.assertEqual(len(router0.routing_table), 2)
        self.assertTrue(all(e.protocol == "CONNECTED" for e in router0.routing_table))

        # DHCP her iki alt agdaki 5 bilgisayara da IP atamis olmali
        self.assertEqual(pc0.get_interface("eth0").ip_address, "192.168.1.10")
        self.assertEqual(pc1.get_interface("eth0").ip_address, "192.168.1.11")
        self.assertEqual(pc2.get_interface("eth0").ip_address, "192.168.1.12")
        self.assertEqual(pc3.get_interface("eth0").ip_address, "192.168.2.10")
        self.assertEqual(pc4.get_interface("eth0").ip_address, "192.168.2.11")

        # Senaryo 1: LAN1 Unicast (PC0 -> PC1)
        sim.run_action(scenarios[0][1])
        sim.run(max_ticks=50)
        self.assertTrue(any("Merhaba PC1!" in str(p.payload) for p in pc1.received_packets))
        self.assertEqual(len(pc2.received_packets), 0)

        # Senaryo 2: DNS + Router uzerinden Unicast (PC0 -> pc3.local)
        sim.run_action(scenarios[1][1])
        sim.run(max_ticks=50)
        self.assertIn("pc3.local", pc0.dns_cache)
        self.assertTrue(any("Merhaba PC3!" in str(p.payload) and p.ttl == 63 for p in pc3.received_packets))

        # Senaryo 3: IGMP + Multicast (PC1 uye, PC2 uye degil)
        sim.run_action(scenarios[2][1])
        sim.run(max_ticks=50)
        self.assertTrue(any(p.dst_ip == "239.1.1.1" for p in pc1.received_packets))
        self.assertFalse(any(p.dst_ip == "239.1.1.1" for p in pc2.received_packets))

        # Senaryo 4: Broadcast (LAN1 alir, Router0 LAN2'ye gecirmez)
        sim.run_action(scenarios[3][1])
        sim.run(max_ticks=50)
        self.assertTrue(any(p.dst_ip == "255.255.255.255" for p in pc1.received_packets))
        self.assertTrue(any(p.dst_ip == "255.255.255.255" for p in pc2.received_packets))
        self.assertEqual(len(pc4.received_packets), 0)

        tx_types = {ev.frame.transmission_type for ev in sim.event_history}
        self.assertEqual(
            tx_types,
            {TransmissionType.UNICAST, TransmissionType.MULTICAST, TransmissionType.BROADCAST},
        )


if __name__ == "__main__":
    unittest.main()
