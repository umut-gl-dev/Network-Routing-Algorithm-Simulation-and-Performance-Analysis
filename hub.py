from network_device import NetworkDevice
from network_frame import NetworkFrame


class Hub(NetworkDevice):
    """
    OSI Katman 1 (Physical Layer) Ag Cihazi: Hub.
    MAC adresi veya IP incelemesi yapmaz; gelen her cerceveyi
    geldigi port haricindeki tum aktif portlara tekrarlar (flood).
    """

    def __init__(self, name: str, port_count: int = 8):
        super().__init__(name, "HUB")
        for _ in range(port_count):
            iface = self.create_network_interface("ETHERNET")
            iface.is_dhcp_enabled = False

    def receive_frame(self, ingress_interface, frame: NetworkFrame):
        if not ingress_interface.oper_up:
            return
        self.received_frames.append((ingress_interface.name, frame))
        self.log(f"{ingress_interface.name} <- {frame} (tum diger portlara tekrarlaniyor)")

        for port in self.network_interfaces["ETHERNET"]:
            if port is ingress_interface:
                continue
            if port.oper_up and port.peer is not None:
                self.send_frame(port, frame)
