from collections import deque
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Union
from network_device import NetworkDevice
from network_frame import NetworkFrame


@dataclass
class FrameEvent:
    """Bir simulasyon adiminda (tick) iki cihaz arasinda iletilen tek bir frame atlayisi (hop)."""
    tick: int
    src_device: NetworkDevice
    src_interface: object
    dst_device: NetworkDevice
    dst_interface: object
    frame: NetworkFrame

    def summary(self) -> str:
        proto = self.frame.ether_type
        payload = self.frame.payload
        if hasattr(payload, "operation"):
            detail = f"ARP {payload.operation} ({payload.sender_ip}->{payload.target_ip})"
        elif hasattr(payload, "protocol"):
            inner = payload.payload
            if hasattr(inner, "message_type"):
                detail = f"DHCP {inner.message_type}"
            elif hasattr(inner, "query_type"):
                detail = f"DNS {inner.query_type} {inner.domain_name}"
            else:
                detail = f"{payload.protocol}: {inner}"
        elif self.frame.ether_type == "IGMP" and isinstance(payload, tuple) and len(payload) >= 2:
            detail = f"IGMP {payload[0]} {payload[1]}"
        else:
            detail = str(payload)

        return (
            f"[Tick {self.tick}] {self.src_device.name}({self.src_interface.name}) -> "
            f"{self.dst_device.name}({self.dst_interface.name}) "
            f"[{self.frame.transmission_type} | {proto}] {detail}"
        )


@dataclass
class PacketEvent:
    """Cihaz ici paket yasam dongusu olayi (DELIVERED, QUEUED, DROPPED, ARP, DHCP, DNS)."""
    tick: int
    device: NetworkDevice
    interface: object
    event_type: str
    detail: str
    frame: Optional[NetworkFrame] = None

    def summary(self) -> str:
        iface_name = self.interface.name if self.interface is not None else "-"
        return f"[Tick {self.tick}] {self.device.name}({iface_name}) [{self.event_type}] {self.detail}"


LogEntry = Union[FrameEvent, PacketEvent]


class NetworkSimulator:
    """Ayrik adimli (discrete-tick) basitlestirilmis ag simulasyon motoru."""

    def __init__(
            self,
            devices: Optional[Sequence[NetworkDevice]] = None,
            on_event: Optional[Callable[[FrameEvent], None]] = None,
            on_start: Optional[Callable[[], None]] = None,
    ):
        self.devices: List[NetworkDevice] = []
        self.tick: int = 0
        self.last_tick: Optional[int] = None
        self.event_history: List[FrameEvent] = []
        self.packet_logs: List[PacketEvent] = []
        self.all_logs: List[LogEntry] = []
        self._current_tick_events: List[FrameEvent] = []
        self._current_tick_all_logs: List[LogEntry] = []
        self.on_event = on_event
        self.on_start = on_start
        self._started: bool = False

        if devices:
            for dev in devices:
                self.add_device(dev)

    def add_device(self, device: NetworkDevice):
        if device not in self.devices:
            self.devices.append(device)
            device.add_frame_observer(self._record_frame_hop)
            device.add_packet_observer(self._record_packet_event)

    def discover_topology(self, root_device: NetworkDevice):
        """Baslangic cihazindan tum bagli cihazlari BFS ile kesfeder ve kaydeder."""
        visited = set()
        queue = deque([root_device])
        while queue:
            current = queue.popleft()
            if current in visited:
                continue
            visited.add(current)
            self.add_device(current)
            neighbors = [peer_iface.device for peer_iface in current.linked_devices.values() if peer_iface.device is not None]
            for iface in current.get_all_interfaces():
                if iface.peer is not None and iface.peer.device is not None:
                    neighbors.append(iface.peer.device)
            for neighbor in neighbors:
                if neighbor not in visited:
                    queue.append(neighbor)

    def _record_frame_hop(self, src_dev, src_iface, dst_dev, dst_iface, frame):
        event = FrameEvent(
            tick=self.tick,
            src_device=src_dev,
            src_interface=src_iface,
            dst_device=dst_dev,
            dst_interface=dst_iface,
            frame=frame,
        )
        self._current_tick_events.append(event)
        self._current_tick_all_logs.append(event)
        self.event_history.append(event)
        self.all_logs.append(event)
        if self.on_event:
            self.on_event(event)

    def _record_packet_event(self, device, interface, event_type, detail, frame=None):
        entry = PacketEvent(
            tick=self.tick,
            device=device,
            interface=interface,
            event_type=event_type,
            detail=detail,
            frame=frame,
        )
        self._current_tick_all_logs.append(entry)
        self.packet_logs.append(entry)
        self.all_logs.append(entry)

    def get_last_tick_logs(self) -> List[LogEntry]:
        return list(self._current_tick_all_logs)

    def has_pending_frames(self) -> bool:
        if not self._started and self.on_start is not None:
            return True
        return any(
            not iface.inbox.empty()
            for dev in self.devices
            for iface in dev.get_all_interfaces()
        )

    def get_links(self) -> List[tuple]:
        """Topolojideki tekil fiziksel/kablosuz baglantilari dondurur."""
        links = []
        seen = set()
        for dev in self.devices:
            for iface in dev.get_all_interfaces():
                if iface.peer is None or iface.peer.device is None:
                    continue
                pair_key = frozenset({id(iface), id(iface.peer)})
                if pair_key in seen:
                    continue
                seen.add(pair_key)
                links.append((dev, iface, iface.peer.device, iface.peer))
        return links

    def run_action(self, action: Callable[[], None]) -> List[FrameEvent]:
        """Bir senaryo aksiyonunu bir sonraki tick olarak calistirir ve uretilen frame'leri dondurur."""
        if self._started or self.last_tick is not None:
            self.tick += 1
        self._started = True
        self.last_tick = self.tick
        self._current_tick_events = []
        self._current_tick_all_logs = []
        action()
        return list(self._current_tick_events)

    def step(self) -> List[FrameEvent]:
        """
        Tum cihazlarda bir tick isler ve bu tick sirasinda olusan frame atlayislarini dondurur.
        Ilk adimda on_start tanimliysa Tick 0 olarak baslatilir.
        """
        if not self._started:
            self._started = True
            if self.on_start is not None:
                self.tick = 0
                self.last_tick = 0
                self._current_tick_events = []
                self._current_tick_all_logs = []
                self.on_start()
                return list(self._current_tick_events)

        self.tick += 1
        self.last_tick = self.tick
        self._current_tick_events = []
        self._current_tick_all_logs = []

        # Faz 1 (Snapshot): Tick basinda kuyruklarda bekleyen frame'leri topla
        # (Ayni tick icinde uretilen yeni frame'ler bir sonraki tick'e birakilir)
        pending_batch = []
        for dev in self.devices:
            for iface in dev.get_all_interfaces():
                count = iface.inbox.qsize()
                for _ in range(count):
                    pending_batch.append((dev, iface, iface.inbox.get()))

        # Faz 2 (Deliver): Toplanan frame'leri cihazlara teslim et
        for dev, iface, frame in pending_batch:
            dev.receive_frame(iface, frame)

        return list(self._current_tick_events)

    def run(self, max_ticks: int = 100) -> int:
        """Kuyruklar bosalana kadar veya max_ticks'e ulasana dek simulasyonu calistirir."""
        steps = 0
        while self.has_pending_frames() and steps < max_ticks:
            self.step()
            steps += 1
        return steps
