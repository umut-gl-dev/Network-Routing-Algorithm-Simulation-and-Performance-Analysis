import unittest

import mac
from arp import ARPPacket
from client import Client
from dhcp import DHCPMessage, DHCPServer, DHCPService
from dns import DNSMessage, DNSServer
from hub import Hub
from network_frame import (
    EtherType,
    NetworkFrame,
    TransmissionType,
    is_broadcast_ip,
    is_multicast_ip,
    is_same_subnet,
)
from remote_access_point import RemoteAccessPoint
from router import Router
from routing_algorithms import (
    bellman_ford,
    build_network_graph,
    compare_algorithms,
    dijkstra,
    floyd_warshall,
    get_shortest_path,
    update_all_routing_tables,
)
from simulator import NetworkSimulator
from switch import Switch


class TestLayer1And2Protocols(unittest.TestCase):
    def test_mac_and_frame_classification(self):
        unicast_mac = mac.generate_mac()
        self.assertTrue(mac.is_unicast_mac(unicast_mac))
        self.assertFalse(mac.is_multicast_mac(unicast_mac))
        self.assertFalse(mac.is_broadcast_mac(unicast_mac))

        mcast_mac = mac.ip_to_multicast_mac("239.1.2.3")
        self.assertEqual(mcast_mac, bytes([0x01, 0x00, 0x5E, 0x01, 0x02, 0x03]))
        self.assertTrue(mac.is_multicast_mac(mcast_mac))
        self.assertFalse(mac.is_unicast_mac(mcast_mac))

        f_uni = NetworkFrame(unicast_mac, mac.generate_mac())
        f_mcast = NetworkFrame(unicast_mac, mcast_mac)
        f_bcast = NetworkFrame(unicast_mac, mac.BROADCAST_MAC)
        self.assertEqual(f_uni.transmission_type, TransmissionType.UNICAST)
        self.assertEqual(f_mcast.transmission_type, TransmissionType.MULTICAST)
        self.assertEqual(f_bcast.transmission_type, TransmissionType.BROADCAST)

        self.assertTrue(is_same_subnet("192.168.1.10", "192.168.1.200", "255.255.255.0"))
        self.assertFalse(is_same_subnet("192.168.1.10", "192.168.2.10", "255.255.255.0"))
        self.assertTrue(is_broadcast_ip("255.255.255.255"))
        self.assertTrue(is_broadcast_ip("192.168.1.255", "255.255.255.0", "192.168.1.10"))
        self.assertFalse(is_broadcast_ip("10.0.0.1", "255.255.255.255", "10.0.0.1"))
        self.assertTrue(is_multicast_ip("239.1.1.1"))
        self.assertFalse(is_multicast_ip("192.168.1.1"))

    def test_hub_repeats_to_all_other_active_ports(self):
        hub = Hub("Hub0", port_count=4)
        pc0, pc1, pc2 = Client("PC0"), Client("PC1"), Client("PC2")
        for idx, pc in enumerate((pc0, pc1, pc2), start=1):
            pc.configure_static(f"10.0.0.{idx}", "255.255.255.0")
            pc.connect_to(hub, "ETHERNET")

        sim = NetworkSimulator([hub, pc0, pc1, pc2])
        pc0.send_raw_frame(pc1.get_interface("eth0").mac_address, "hub-payload")
        sim.run(max_ticks=10)

        self.assertEqual(pc1.received_packets, ["hub-payload"])
        self.assertEqual(pc2.received_packets, [])
        hub_targets = {ev.dst_device for ev in sim.event_history if ev.src_device is hub}
        self.assertEqual(hub_targets, {pc1, pc2})

    def test_switch_mac_learning_and_stale_port_reflood(self):
        sw = Switch("SW0", port_count=4)
        pc0, pc1, pc2 = Client("PC0"), Client("PC1"), Client("PC2")
        for idx, pc in enumerate((pc0, pc1, pc2), start=1):
            pc.configure_static(f"10.0.0.{idx}", "255.255.255.0")
            pc.connect_to(sw, "ETHERNET")

        sim = NetworkSimulator([sw, pc0, pc1, pc2])
        # PC1 announces -> Switch learns PC1 MAC
        pc1.send_raw_frame(mac.BROADCAST_MAC, "hello")
        sim.run(max_ticks=10)
        sim.event_history.clear()

        # Unicast PC0 -> PC1 must only exit to PC1
        pc0.send_raw_frame(pc1.get_interface("eth0").mac_address, "only-pc1")
        sim.run(max_ticks=10)
        self.assertIn("only-pc1", pc1.received_packets)
        self.assertEqual([ev.dst_device for ev in sim.event_history if ev.src_device is sw], [pc1])

        # Move PC1 to another port (eth3) -> stale MAC entry on eth1 must be cleared & re-learned
        pc1.disconnect_from(sw)
        sw.get_interface("eth1").disable()
        pc1.connect_to(sw, "ETHERNET", auto_dhcp=False)
        sw.get_interface("eth1").enable()

        sim.event_history.clear()
        pc0.send_raw_frame(pc1.get_interface("eth0").mac_address, "after-move")
        sim.run(max_ticks=10)
        self.assertIn("after-move", pc1.received_packets)

    def test_remote_access_point_wlan_ethernet_bridging(self):
        ap = RemoteAccessPoint("AP0", ssid="CampusWiFi")
        wired = Client("WiredPC")
        wireless = Client("WirelessPC")

        wired.configure_static("192.168.50.1", "255.255.255.0", interface_name="eth0")
        wireless.configure_static("192.168.50.2", "255.255.255.0", interface_name="wlan0")

        sim = NetworkSimulator([ap, wired, wireless])
        wired.connect_to(ap, "ETHERNET")
        wireless.connect_to(ap)

        self.assertTrue(wireless.get_interface("wlan0").link_up)
        wireless.send_unicast("192.168.50.1", "over-wifi")
        sim.run(max_ticks=15)

        self.assertEqual(len(wired.received_packets), 1)
        self.assertEqual(wired.received_packets[0].payload, "over-wifi")
        self.assertIn(wireless.get_interface("wlan0").mac_address, ap.associated_clients)


class TestARPProtocol(unittest.TestCase):
    def test_arp_resolution_queues_and_flushes_multiple_packets(self):
        sw = Switch("SW", port_count=4)
        pc0, pc1 = Client("PC0"), Client("PC1")
        pc0.configure_static("192.168.1.10", "255.255.255.0")
        pc1.configure_static("192.168.1.11", "255.255.255.0")

        sim = NetworkSimulator([sw, pc0, pc1])
        pc0.connect_to(sw, "ETHERNET")
        pc1.connect_to(sw, "ETHERNET")

        # Send two packets before ARP resolves
        pc0.send_unicast("192.168.1.11", "pkt-1")
        pc0.send_unicast("192.168.1.11", "pkt-2")
        sim.run(max_ticks=20)

        self.assertEqual([p.payload for p in pc1.received_packets], ["pkt-1", "pkt-2"])
        self.assertEqual(pc0.lookup_arp("192.168.1.11"), pc1.get_interface("eth0").mac_address)
        self.assertEqual(pc1.lookup_arp("192.168.1.10"), pc0.get_interface("eth0").mac_address)
        self.assertEqual(pc0.pending_arp_packets, {})

        # Only 1 ARP Request should have been sent despite 2 queued packets
        arp_reqs = [
            ev for ev in sim.event_history
            if ev.src_device is pc0
            and isinstance(ev.frame.payload, ARPPacket)
            and ev.frame.payload.operation == "REQUEST"
        ]
        self.assertEqual(len(arp_reqs), 1)


class TestDHCPProtocol(unittest.TestCase):
    def test_standalone_dhcp_dora_and_pool_exhaustion_nak(self):
        sw = Switch("SW", port_count=6)
        dhcp = DHCPServer(
            "DHCP",
            ip_address="10.0.0.2",
            subnet_mask="255.255.255.0",
            start_ip="10.0.0.10",
            end_ip="10.0.0.11",
            gateway_ip="10.0.0.1",
            dns_server_ip="10.0.0.3",
        )
        pc0, pc1, pc2 = Client("PC0"), Client("PC1"), Client("PC2")

        sim = NetworkSimulator([sw, dhcp, pc0, pc1, pc2])
        dhcp.connect_to(sw, "ETHERNET")
        pc0.connect_to(sw, "ETHERNET")
        pc1.connect_to(sw, "ETHERNET")
        sim.run(max_ticks=20)

        self.assertEqual(pc0.get_interface("eth0").ip_address, "10.0.0.10")
        self.assertEqual(pc0.get_interface("eth0").gateway_address, "10.0.0.1")
        self.assertEqual(pc0.get_interface("eth0").dns_server_address, "10.0.0.3")
        self.assertEqual(pc1.get_interface("eth0").ip_address, "10.0.0.11")

        # 3rd client exceeds pool -> gets NAK, IP stays None, pending xid cleaned
        pc2.connect_to(sw, "ETHERNET")
        sim.run(max_ticks=20)
        self.assertIsNone(pc2.get_interface("eth0").ip_address)
        self.assertEqual(pc2._pending_dhcp_xids, {})

    def test_dhcp_service_rejects_stolen_or_out_of_pool_request(self):
        svc = DHCPService(
            subnet_mask="255.255.255.0",
            start_ip="192.168.1.10",
            end_ip="192.168.1.20",
            gateway_ip="192.168.1.1",
            server_ip="192.168.1.2",
        )
        mac_a = mac.generate_mac()
        mac_b = mac.generate_mac()

        offer_a = svc.handle_message(DHCPMessage("DISCOVER", mac_a, 1001), "192.168.1.2")
        self.assertEqual(offer_a.message_type, "OFFER")
        ack_a = svc.handle_message(
            DHCPMessage("REQUEST", mac_a, 1001, offered_ip=offer_a.offered_ip, server_ip="192.168.1.2"),
            "192.168.1.2",
        )
        self.assertEqual(ack_a.message_type, "ACK")

        # Client B attempts to request Client A's leased IP
        nak_stolen = svc.handle_message(
            DHCPMessage("REQUEST", mac_b, 1002, offered_ip=offer_a.offered_ip, server_ip="192.168.1.2"),
            "192.168.1.2",
        )
        self.assertEqual(nak_stolen.message_type, "NAK")

        # Client B attempts to request gateway IP
        nak_gw = svc.handle_message(
            DHCPMessage("REQUEST", mac_b, 1003, offered_ip="192.168.1.1", server_ip="192.168.1.2"),
            "192.168.1.2",
        )
        self.assertEqual(nak_gw.message_type, "NAK")

    def test_multiple_dhcp_servers_client_accepts_single_offer(self):
        sw = Switch("SW", port_count=4)
        dhcp1 = DHCPServer("DHCP1", ip_address="10.0.1.2", start_ip="10.0.1.10", end_ip="10.0.1.20")
        dhcp2 = DHCPServer("DHCP2", ip_address="10.0.1.3", start_ip="10.0.1.50", end_ip="10.0.1.60")
        pc = Client("PC")

        sim = NetworkSimulator([sw, dhcp1, dhcp2, pc])
        dhcp1.connect_to(sw, "ETHERNET")
        dhcp2.connect_to(sw, "ETHERNET")
        pc.connect_to(sw, "ETHERNET")
        sim.run(max_ticks=20)

        self.assertIsNotNone(pc.get_interface("eth0").ip_address)
        req_count = sum(
            1 for ev in sim.event_history
            if ev.src_device is pc
            and hasattr(ev.frame.payload, "payload")
            and isinstance(ev.frame.payload.payload, DHCPMessage)
            and ev.frame.payload.payload.message_type == "REQUEST"
        )
        self.assertEqual(req_count, 1)


class TestDNSProtocol(unittest.TestCase):
    def test_standalone_dns_query_cache_and_nxdomain(self):
        sw = Switch("SW", port_count=4)
        dns = DNSServer(
            "DNS",
            ip_address="192.168.1.3",
            records={"web.local": "192.168.1.50"},
        )
        pc = Client("PC")
        web = Client("WEB")
        pc.configure_static("192.168.1.10", "255.255.255.0", dns_server_address="192.168.1.3")
        web.configure_static("192.168.1.50", "255.255.255.0")

        sim = NetworkSimulator([sw, dns, pc, web])
        dns.connect_to(sw, "ETHERNET")
        pc.connect_to(sw, "ETHERNET")
        web.connect_to(sw, "ETHERNET")

        pc.send_unicast("web.local", "GET /")
        sim.run(max_ticks=30)

        self.assertEqual(pc.dns_cache.get("web.local"), "192.168.1.50")
        self.assertEqual([p.payload for p in web.received_packets], ["GET /"])

        # NXDOMAIN
        pc.send_unicast("missing.local", "GET /404")
        sim.run(max_ticks=20)
        self.assertNotIn("missing.local", pc.dns_cache)
        self.assertEqual(pc.pending_dns_packets, {})

    def test_router_dns_across_multihop_routers(self):
        # PC0 -- R1 -- R2 -- PC_remote, where R1 provides DNS at 192.168.1.1
        r1 = Router("R1", port_count=4)
        r2 = Router("R2", port_count=4)
        pc0 = Client("PC0")
        pc_remote = Client("PCRemote")

        pc0.connect_to(r1, "ETHERNET", auto_dhcp=False)
        r1.connect_to(r2, "ETHERNET", auto_dhcp=False, cable_type="CAT6", distance=10)
        pc_remote.connect_to(r2, "ETHERNET", auto_dhcp=False)

        r1.configure_interface("eth0", "192.168.1.1", "255.255.255.0")
        r1.configure_interface("eth1", "172.16.0.1", "255.255.255.252")
        r2.configure_interface("eth0", "172.16.0.2", "255.255.255.252")
        r2.configure_interface("eth1", "10.0.2.1", "255.255.255.0")

        pc0.configure_static("192.168.1.10", "255.255.255.0", gateway_address="192.168.1.1", dns_server_address="192.168.1.1")
        pc_remote.configure_static("10.0.2.10", "255.255.255.0", gateway_address="10.0.2.1", dns_server_address="192.168.1.1")

        r1.enable_dns({"pc0.local": "192.168.1.10"})
        update_all_routing_tables([r1, r2], "DIJKSTRA")

        sim = NetworkSimulator([r1, r2, pc0, pc_remote])
        pc_remote.send_unicast("pc0.local", "remote-hello")
        sim.run(max_ticks=40)

        self.assertEqual(pc_remote.dns_cache.get("pc0.local"), "192.168.1.10")
        self.assertEqual([p.payload for p in pc0.received_packets], ["remote-hello"])
        self.assertEqual(pc0.received_packets[0].ttl, 62)


class TestIGMPMulticastAndBroadcast(unittest.TestCase):
    def test_igmp_join_and_leave_on_switch(self):
        sw = Switch("SW", port_count=4)
        src, sub, non_sub = Client("SRC"), Client("SUB"), Client("NONSUB")
        src.configure_static("192.168.1.10", "255.255.255.0")
        sub.configure_static("192.168.1.11", "255.255.255.0")
        non_sub.configure_static("192.168.1.12", "255.255.255.0")

        sim = NetworkSimulator([sw, src, sub, non_sub])
        src.connect_to(sw, "ETHERNET")
        sub.connect_to(sw, "ETHERNET")
        non_sub.connect_to(sw, "ETHERNET")

        sub.join_multicast_group("239.1.1.1")
        sim.run(max_ticks=10)

        sim.event_history.clear()
        src.send_multicast("239.1.1.1", "stream-1")
        sim.run(max_ticks=10)

        self.assertEqual([p.payload for p in sub.received_packets], ["stream-1"])
        self.assertEqual(non_sub.received_packets, [])
        sw_targets = [ev.dst_device for ev in sim.event_history if ev.src_device is sw]
        self.assertEqual(sw_targets, [sub])

        # After leaving, switch must not flood the group to non-members
        sub.leave_multicast_group("239.1.1.1")
        sim.run(max_ticks=10)
        sim.event_history.clear()

        src.send_multicast("239.1.1.1", "stream-2")
        sim.run(max_ticks=10)
        self.assertEqual([p.payload for p in sub.received_packets], ["stream-1"])
        self.assertEqual(non_sub.received_packets, [])
        sw_targets_after = [ev.dst_device for ev in sim.event_history if ev.src_device is sw]
        self.assertEqual(sw_targets_after, [])

    def test_igmp_leave_on_chained_switch_preserves_remaining_subscriber(self):
        sw_up = Switch("SW_UP", port_count=4)
        sw_down = Switch("SW_DOWN", port_count=4)
        src = Client("SRC")
        sub1 = Client("SUB1")
        sub2 = Client("SUB2")

        src.configure_static("192.168.1.10", "255.255.255.0")
        sub1.configure_static("192.168.1.11", "255.255.255.0")
        sub2.configure_static("192.168.1.12", "255.255.255.0")

        sim = NetworkSimulator([sw_up, sw_down, src, sub1, sub2])
        src.connect_to(sw_up, "ETHERNET")
        sw_up.connect_to(sw_down, "ETHERNET")
        sub1.connect_to(sw_down, "ETHERNET")
        sub2.connect_to(sw_down, "ETHERNET")

        sub1.join_multicast_group("239.1.1.1")
        sub2.join_multicast_group("239.1.1.1")
        sim.run(max_ticks=15)

        # SUB1 ayrilsa bile SUB2 hala SW_DOWN uzerinde oldugundan SW_UP -> SW_DOWN akisi kesilmemeli
        sub1.leave_multicast_group("239.1.1.1")
        sim.run(max_ticks=15)

        src.send_multicast("239.1.1.1", "still-subscribed")
        sim.run(max_ticks=15)

        self.assertEqual(sub1.received_packets, [])
        self.assertEqual([p.payload for p in sub2.received_packets], ["still-subscribed"])

    def test_router_isolates_limited_and_directed_broadcast_and_multicast(self):
        r = Router("R0", port_count=2)
        sw1 = Switch("SW1", port_count=4)
        sw2 = Switch("SW2", port_count=4)
        pc1, pc2, pc3 = Client("PC1"), Client("PC2"), Client("PC3")

        r.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        r.connect_to(sw2, "ETHERNET", auto_dhcp=False)
        pc1.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        pc2.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        pc3.connect_to(sw2, "ETHERNET", auto_dhcp=False)

        r.configure_interface("eth0", "192.168.1.1", "255.255.255.0")
        r.configure_interface("eth1", "192.168.2.1", "255.255.255.0")
        pc1.configure_static("192.168.1.10", "255.255.255.0", "192.168.1.1")
        pc2.configure_static("192.168.1.11", "255.255.255.0", "192.168.1.1")
        pc3.configure_static("192.168.2.10", "255.255.255.0", "192.168.2.1")

        sim = NetworkSimulator([r, sw1, sw2, pc1, pc2, pc3])
        pc1.send_broadcast("lan1-bcast")
        pc1.send_unicast("192.168.2.255", "cross-subnet-bcast")
        pc3.join_multicast_group("239.2.2.2")
        pc1.send_multicast("239.2.2.2", "mcast-blocked")
        sim.run(max_ticks=25)

        self.assertEqual([p.payload for p in pc2.received_packets], ["lan1-bcast"])
        self.assertEqual(pc3.received_packets, [])


class TestRoutingAndForwarding(unittest.TestCase):
    def test_ttl_expiration_and_local_delivery_at_ttl_1(self):
        r1 = Router("R1", port_count=2)
        r2 = Router("R2", port_count=2)
        pc1, pc2 = Client("PC1"), Client("PC2")

        pc1.connect_to(r1, "ETHERNET", auto_dhcp=False)
        r1.connect_to(r2, "ETHERNET", auto_dhcp=False)
        pc2.connect_to(r2, "ETHERNET", auto_dhcp=False)

        r1.configure_interface("eth0", "10.1.0.1", "255.255.255.0")
        r1.configure_interface("eth1", "172.16.0.1", "255.255.255.252")
        r2.configure_interface("eth0", "172.16.0.2", "255.255.255.252")
        r2.configure_interface("eth1", "10.2.0.1", "255.255.255.0")

        pc1.configure_static("10.1.0.10", "255.255.255.0", "10.1.0.1")
        pc2.configure_static("10.2.0.10", "255.255.255.0", "10.2.0.1")
        update_all_routing_tables([r1, r2], "DIJKSTRA")

        sim = NetworkSimulator([r1, r2, pc1, pc2])
        # TTL=1 cannot cross R1
        pc1.send_ip_packet("10.2.0.10", "ttl1-drop", ttl=1)
        # TTL=1 addressed to R1's own IP IS delivered locally
        pc1.send_ip_packet("10.1.0.1", "ttl1-local", ttl=1)
        sim.run(max_ticks=20)

        self.assertEqual(pc2.received_packets, [])
        self.assertEqual([p.payload for p in r1.received_packets], ["ttl1-local"])

    def test_shortest_path_algorithms_and_reroute_on_link_cut(self):
        r1 = Router("R1", port_count=4)
        r2 = Router("R2", port_count=4)
        r3 = Router("R3", port_count=4)
        pc1, pc3 = Client("PC1"), Client("PC3")

        pc1.connect_to(r1, "ETHERNET", auto_dhcp=False)
        pc3.connect_to(r3, "ETHERNET", auto_dhcp=False)

        # Direct slow link R1-R3 vs fast two-hop R1-R2-R3
        r1.connect_to(r3, "ETHERNET", auto_dhcp=False, cable_type="SERIAL_RS232", distance=10)
        r1.connect_to(r2, "ETHERNET", auto_dhcp=False, cable_type="FIBER_OM4", distance=10)
        r2.connect_to(r3, "ETHERNET", auto_dhcp=False, cable_type="FIBER_OM4", distance=10)

        r1.configure_interface("eth0", "10.1.0.1", "255.255.255.0")
        r1.configure_interface("eth1", "172.16.1.1", "255.255.255.252")
        r1.configure_interface("eth2", "172.16.2.1", "255.255.255.252")

        r2.configure_interface("eth0", "172.16.2.2", "255.255.255.252")
        r2.configure_interface("eth1", "172.16.3.1", "255.255.255.252")

        r3.configure_interface("eth0", "10.3.0.1", "255.255.255.0")
        r3.configure_interface("eth1", "172.16.1.2", "255.255.255.252")
        r3.configure_interface("eth2", "172.16.3.2", "255.255.255.252")

        pc1.configure_static("10.1.0.10", "255.255.255.0", "10.1.0.1")
        pc3.configure_static("10.3.0.10", "255.255.255.0", "10.3.0.1")

        routers = [r1, r2, r3]
        cmp = compare_algorithms(routers, "R1", "R3")
        for algo in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"):
            self.assertEqual(cmp[algo]["path"], ["R1", "R2", "R3"])

        update_all_routing_tables(routers, "BELLMAN_FORD")
        # R1's route to transit link R2-R3 (172.16.3.0/30) must use the cheaper R2 path, not R3!
        transit_route = r1.lookup_route("172.16.3.1")
        self.assertEqual(transit_route.next_hop, "172.16.2.2")

        sim = NetworkSimulator([r1, r2, r3, pc1, pc3])
        pc1.send_unicast("10.3.0.10", "via-r2")
        sim.run(max_ticks=30)
        self.assertEqual(pc3.received_packets[-1].payload, "via-r2")
        self.assertEqual(pc3.received_packets[-1].ttl, 61)  # 3 router hops (R1, R2, R3)

        # Cut R1-R2 and recompute -> falls back to direct R1-R3 link (2 router hops)
        r1.disconnect_from(r2)
        update_all_routing_tables(routers, "FLOYD_WARSHALL")
        pc1.send_unicast("10.3.0.10", "via-direct-r3")
        sim.run(max_ticks=30)
        self.assertEqual(pc3.received_packets[-1].payload, "via-direct-r3")
        self.assertEqual(pc3.received_packets[-1].ttl, 62)  # 2 router hops (R1, R3)

    def test_router_dhcp_multiple_subnets_and_standalone_dns_across_router(self):
        r0 = Router("R0", port_count=2)
        sw1 = Switch("SW1", port_count=4)
        sw2 = Switch("SW2", port_count=4)
        dns = DNSServer(
            "DNS",
            ip_address="192.168.1.3",
            subnet_mask="255.255.255.0",
            gateway_ip="192.168.1.1",
            records={"pc1.local": "192.168.1.10"},
        )
        pc_lan1 = Client("PC1")
        pc_lan2 = Client("PC2")

        r0.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        r0.connect_to(sw2, "ETHERNET", auto_dhcp=False)
        r0.configure_interface("eth0", "192.168.1.1", "255.255.255.0")
        r0.configure_interface("eth1", "192.168.2.1", "255.255.255.0")
        r0.enable_dhcp("eth0", "192.168.1.10", "192.168.1.20", dns_server_ip="192.168.1.3")
        r0.enable_dhcp("eth1", "192.168.2.10", "192.168.2.20", dns_server_ip="192.168.1.3")

        sim = NetworkSimulator([r0, sw1, sw2, dns, pc_lan1, pc_lan2])
        dns.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        pc_lan1.connect_to(sw1, "ETHERNET")
        pc_lan2.connect_to(sw2, "ETHERNET")
        sim.run(max_ticks=30)

        self.assertEqual(pc_lan1.get_interface("eth0").ip_address, "192.168.1.10")
        self.assertEqual(pc_lan2.get_interface("eth0").ip_address, "192.168.2.10")
        self.assertEqual(pc_lan2.get_interface("eth0").dns_server_address, "192.168.1.3")

        # PC2 in LAN2 resolves pc1.local from standalone DNSServer in LAN1, then sends packet to PC1
        pc_lan2.send_unicast("pc1.local", "cross-subnet-dns")
        sim.run(max_ticks=30)
        self.assertEqual(pc_lan2.dns_cache.get("pc1.local"), "192.168.1.10")
        self.assertEqual([p.payload for p in pc_lan1.received_packets], ["cross-subnet-dns"])
        self.assertEqual(pc_lan1.received_packets[0].ttl, 63)

    def test_off_subnet_without_gateway_is_dropped(self):
        sw = Switch("SW", port_count=2)
        pc = Client("PC")
        pc.configure_static("192.168.1.10", "255.255.255.0", gateway_address=None)
        sim = NetworkSimulator([sw, pc])
        pc.connect_to(sw, "ETHERNET")

        sent = pc.send_unicast("10.0.0.5", "no-gw")
        self.assertFalse(sent)
        self.assertTrue(any(ev.event_type == "DROPPED" for ev in sim.packet_logs))

    def test_router_dhcp_and_dns_can_be_toggled_on_and_off(self):
        r0 = Router("R0", port_count=2)
        sw = Switch("SW0", port_count=4)
        pc = Client("PC0")
        r0.connect_to(sw, "ETHERNET", auto_dhcp=False)
        r0.configure_interface("eth0", "192.168.10.1", "255.255.255.0")

        r0.enable_dhcp("eth0", "192.168.10.10", "192.168.10.20", dns_server_ip="192.168.10.1")
        r0.enable_dns({"srv.local": "192.168.10.1"})
        self.assertIn("eth0", r0.dhcp_services)
        self.assertIsNotNone(r0.dns_service)

        # Kapatıldıktan sonra DHCP servisi ve DNS servisi yanıt vermemeli
        self.assertTrue(r0.disable_dhcp("eth0"))
        self.assertNotIn("eth0", r0.dhcp_services)
        self.assertTrue(r0.disable_dns())
        self.assertIsNone(r0.dns_service)

        sim = NetworkSimulator([r0, sw, pc])
        pc.connect_to(sw, "ETHERNET", auto_dhcp=True)
        sim.run(max_ticks=15)
        self.assertIsNone(pc.get_interface("eth0").ip_address)

        # Tekrar açıldığında DHCP ve DNS çalışmalı
        r0.enable_dhcp("eth0", "192.168.10.10", "192.168.10.20", dns_server_ip="192.168.10.1")
        r0.enable_dns()
        r0.add_dns_record("srv.local", "192.168.10.1")
        pc.dhcp_discover()
        sim.run(max_ticks=20)
        self.assertEqual(pc.get_interface("eth0").ip_address, "192.168.10.10")

        pc.resolve_dns("srv.local")
        sim.run(max_ticks=20)
        self.assertEqual(pc.dns_cache.get("srv.local"), "192.168.10.1")
        self.assertTrue(r0.remove_dns_record("srv.local"))
        self.assertIsNone(r0.dns_service.resolve("srv.local"))

    def test_single_sided_router_port_disable_reroutes_cleanly(self):
        r1 = Router("R1", port_count=4)
        r2 = Router("R2", port_count=4)
        r3 = Router("R3", port_count=4)
        pc1 = Client("PC1")
        pc3 = Client("PC3")

        pc1.connect_to(r1, "ETHERNET", auto_dhcp=False, cable_type="CAT6", distance=10)
        r1.configure_interface("eth0", "10.1.0.1", "255.255.255.0")
        pc1.configure_static("10.1.0.10", "255.255.255.0", "10.1.0.1")

        pc3.connect_to(r3, "ETHERNET", auto_dhcp=False, cable_type="CAT6", distance=10)
        r3.configure_interface("eth0", "10.3.0.1", "255.255.255.0")
        pc3.configure_static("10.3.0.10", "255.255.255.0", "10.3.0.1")

        # Ucuz yol: R1 -> R2 -> R3, Pahali yedek yol: R1 -> R3
        r1.connect_to(r2, "ETHERNET", auto_dhcp=False, cable_type="FIBER_OM3", distance=50)
        r1.configure_interface("eth1", "172.16.1.1", "255.255.255.252")
        r2.configure_interface("eth0", "172.16.1.2", "255.255.255.252")

        r2.connect_to(r3, "ETHERNET", auto_dhcp=False, cable_type="FIBER_OM4", distance=50)
        r2.configure_interface("eth1", "172.16.2.1", "255.255.255.252")
        r3.configure_interface("eth1", "172.16.2.2", "255.255.255.252")

        r1.connect_to(r3, "ETHERNET", auto_dhcp=False, cable_type="SERIAL_V35", distance=500)
        r1.configure_interface("eth2", "172.16.3.1", "255.255.255.252")
        r3.configure_interface("eth2", "172.16.3.2", "255.255.255.252")

        routers = [r1, r2, r3]
        update_all_routing_tables(routers, algorithm="DIJKSTRA")
        self.assertEqual(compare_algorithms(routers, "R1", "R3")["DIJKSTRA"]["path"], ["R1", "R2", "R3"])

        # R2'nin R1'e bakan portunu tek tarafli kapat (R1.eth1 hala oper_up=True!)
        r2.get_interface("eth0").disable()
        self.assertTrue(r1.get_interface("eth1").oper_up)
        self.assertFalse(r2.get_interface("eth0").oper_up)

        # Graf simetrik olarak R1->R2 kenarini kaldirip R1->R3 yedek yolunu secmeli
        update_all_routing_tables(routers, algorithm="DIJKSTRA")
        self.assertEqual(compare_algorithms(routers, "R1", "R3")["DIJKSTRA"]["path"], ["R1", "R3"])

        sim = NetworkSimulator([r1, r2, r3, pc1, pc3])
        pc1.send_unicast("10.3.0.10", "via-backup-after-port-down")
        sim.run(max_ticks=30)
        self.assertEqual([p.payload for p in pc3.received_packets], ["via-backup-after-port-down"])
        self.assertEqual(pc3.received_packets[0].ttl, 62)

        # R2 portu tekrar acildiginda kisa yol geri gelmeli
        r2.get_interface("eth0").enable()
        update_all_routing_tables(routers, algorithm="DIJKSTRA")
        self.assertEqual(compare_algorithms(routers, "R1", "R3")["DIJKSTRA"]["path"], ["R1", "R2", "R3"])


class TestSimulatorEndToEnd(unittest.TestCase):
    def test_all_devices_local_and_remote_lans_via_simulator(self):
        # LAN 1: Hub1 (PC_Hub) + Switch1 (PC_LAN1, DHCPServer, DNSServer, R1)
        hub1 = Hub("Hub1", port_count=4)
        sw1 = Switch("SW1", port_count=6)
        dhcp1 = DHCPServer(
            "DHCP1",
            ip_address="192.168.1.2",
            subnet_mask="255.255.255.0",
            start_ip="192.168.1.10",
            end_ip="192.168.1.50",
            gateway_ip="192.168.1.1",
            dns_server_ip="192.168.1.3",
        )
        dns1 = DNSServer(
            "DNS1",
            ip_address="192.168.1.3",
            subnet_mask="255.255.255.0",
            gateway_ip="192.168.1.1",
        )
        pc_hub = Client("PC_Hub")
        pc_lan1 = Client("PC_LAN1")

        # Backbone: R1 -- R2 -- R3
        r1 = Router("R1", port_count=4)
        r2 = Router("R2", port_count=4)
        r3 = Router("R3", port_count=4)

        # LAN 2 (Remote): Switch2 (R3, AP1->PC_WiFi, PC_LAN2)
        sw2 = Switch("SW2", port_count=4)
        ap1 = RemoteAccessPoint("AP1", ssid="RemoteWiFi")
        pc_wifi = Client("PC_WiFi")
        pc_lan2 = Client("PC_LAN2")

        # Fiziksel ve kablosuz bağlantılar
        r1.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        dhcp1.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        dns1.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        hub1.connect_to(sw1, "ETHERNET", auto_dhcp=False)

        r1.connect_to(r2, "ETHERNET", auto_dhcp=False, cable_type="FIBER_OM4", distance=20)
        r2.connect_to(r3, "ETHERNET", auto_dhcp=False, cable_type="FIBER_OM4", distance=20)
        r3.connect_to(sw2, "ETHERNET", auto_dhcp=False)
        ap1.connect_to(sw2, "ETHERNET", auto_dhcp=False)

        # Router arayüzleri ve yönlendirme tablosu
        r1.configure_interface("eth0", "192.168.1.1", "255.255.255.0")
        r1.configure_interface("eth1", "172.16.1.1", "255.255.255.252")
        r2.configure_interface("eth0", "172.16.1.2", "255.255.255.252")
        r2.configure_interface("eth1", "172.16.2.1", "255.255.255.252")
        r3.configure_interface("eth0", "172.16.2.2", "255.255.255.252")
        r3.configure_interface("eth1", "10.20.0.1", "255.255.255.0")
        r3.enable_dhcp("eth1", "10.20.0.10", "10.20.0.50", dns_server_ip="192.168.1.3")

        update_all_routing_tables([r1, r2, r3], "DIJKSTRA")

        # Simulator topolojiyi tek kökten keşfetmeli (bağlı tüm 13 cihaz)
        pc_hub.connect_to(hub1, "ETHERNET", auto_dhcp=False)
        pc_lan1.connect_to(sw1, "ETHERNET", auto_dhcp=False)
        pc_wifi.connect_to(ap1, auto_dhcp=False)
        pc_lan2.connect_to(sw2, "ETHERNET", auto_dhcp=False)

        sim = NetworkSimulator(
            on_start=lambda: [
                pc.dhcp_discover() for pc in (pc_hub, pc_lan1, pc_wifi, pc_lan2)
            ]
        )
        sim.discover_topology(pc_hub)
        self.assertEqual(len(sim.devices), 13)

        # Tick 0..N: Tüm istemciler DHCP ile IP alır
        sim.run(max_ticks=40)
        pc_hub_ip = pc_hub.get_interface("eth0").ip_address
        pc_lan1_ip = pc_lan1.get_interface("eth0").ip_address
        pc_wifi_ip = pc_wifi.get_interface("wlan0").ip_address
        pc_lan2_ip = pc_lan2.get_interface("eth0").ip_address

        self.assertTrue(pc_hub_ip.startswith("192.168.1."))
        self.assertTrue(pc_lan1_ip.startswith("192.168.1."))
        self.assertTrue(pc_wifi_ip.startswith("10.20.0."))
        self.assertTrue(pc_lan2_ip.startswith("10.20.0."))

        dns1.add_record("hub.local", pc_hub_ip)
        dns1.add_record("wifi.local", pc_wifi_ip)

        # 1. Yerel LAN1 iletişimi (Hub -> Switch -> PC_LAN1)
        sim.run_action(lambda: pc_hub.send_unicast(pc_lan1_ip, "local-lan1"))
        sim.run(max_ticks=30)
        self.assertEqual(pc_lan1.received_packets[-1].payload, "local-lan1")
        self.assertEqual(pc_lan1.received_packets[-1].ttl, 64)

        # 2. Yerel LAN2 iletişimi (WLAN -> AP -> Switch -> PC_LAN2)
        sim.run_action(lambda: pc_wifi.send_unicast(pc_lan2_ip, "local-lan2"))
        sim.run(max_ticks=30)
        self.assertEqual(pc_lan2.received_packets[-1].payload, "local-lan2")
        self.assertEqual(pc_lan2.received_packets[-1].ttl, 64)

        # 3. Uzak LAN1 -> LAN2 (DNS + 3 Router + AP -> PC_WiFi)
        sim.run_action(lambda: pc_hub.send_unicast("wifi.local", "lan1-to-remote-wifi"))
        sim.run(max_ticks=50)
        self.assertEqual(pc_wifi.received_packets[-1].payload, "lan1-to-remote-wifi")
        self.assertEqual(pc_wifi.received_packets[-1].ttl, 61)

        # 4. Uzak LAN2 -> LAN1 (WLAN -> AP -> 3 Router -> DNS1 ve geri dönüş -> PC_Hub)
        sim.run_action(lambda: pc_wifi.send_unicast("hub.local", "remote-wifi-to-hub"))
        sim.run(max_ticks=50)
        self.assertEqual(pc_hub.received_packets[-1].payload, "remote-wifi-to-hub")
        self.assertEqual(pc_hub.received_packets[-1].ttl, 61)

        # 5. Log özetlerinin hatasız üretildiğini doğrula
        summaries = [entry.summary() for entry in sim.all_logs]
        self.assertGreater(len(summaries), 0)

    def test_empty_or_missing_start_in_routing_algorithms(self):
        self.assertEqual(dijkstra({}, "R1"), ({}, {}))
        self.assertEqual(bellman_ford({}, "R1"), ({}, {}))
        self.assertEqual(floyd_warshall({}, "R1"), ({}, {}))
        self.assertEqual(get_shortest_path({}, "R1", "R2"), [])
        self.assertEqual(build_network_graph([]), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
