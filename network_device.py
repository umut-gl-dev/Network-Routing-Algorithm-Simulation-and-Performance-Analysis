import network_interface as nif

class NetworkDevice:
    def __init__(
            self,
            name:str,
            device_type:str
    ):
        self.network_interfaces = list() # kayıtlı ağ arayüzleri

        self.name = name
        self.device_type = device_type # cihazın türü (örn: client, hub, switch, router)

    def info(self):
        return (
            f"INFO",
            f"Device Name: {self.name}",
            f"Device Type: {self.device_type}",
        )

    def get_mac(self, name):
        for interface in self.network_interfaces:
            if interface.name == name:
                return interface.get_mac_address()

    def create_interface(self, name, interface_type):
        self.network_interfaces.append(nif.NetworkInterface(name, interface_type))