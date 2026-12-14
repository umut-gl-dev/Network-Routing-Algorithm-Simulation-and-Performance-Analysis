import ipaddress
import math
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Dict, List, Optional, Tuple

import cable
import mac
from client import Client
from dhcp import DHCPServer
from dns import DNSServer
from hub import Hub
from network_frame import is_multicast_ip
from remote_access_point import RemoteAccessPoint
from router import Router
from routing_algorithms import compare_algorithms, update_all_routing_tables
from simulator import FrameEvent, NetworkSimulator, PacketEvent
from switch import Switch


CABLE_STYLE = {
    "WAN_SERIAL": {"color": "#c96f6f", "dash": (7, 4), "label": "Seri WAN"},
    "COPPER": {"color": "#6e7d91", "dash": None, "label": "Bakır (Copper)"},
    "DATACENTER": {"color": "#5a9aa8", "dash": None, "label": "Veri Merkezi"},
    "FIBER_MULTIMODE": {"color": "#cf8a5d", "dash": None, "label": "Fiber (Multi-Mode)"},
    "FIBER_SINGLEMODE": {"color": "#bfa354", "dash": None, "label": "Fiber (Single-Mode)"},
    "WLAN": {"color": "#8f7ec2", "dash": (4, 4), "label": "Kablosuz (WLAN)"},
}

SIM_LOG_COLORS = {
    "ARP": "#e6b966",
    "DHCP": "#7cd49c",
    "DNS": "#b89cf7",
    "MULTICAST": "#e88db4",
    "BROADCAST": "#6ec6d9",
    "UNICAST": "#7eb6f2",
    "DELIVERED": "#6fd1a6",
    "QUEUED": "#e5a166",
    "DROPPED": "#e67e7e",
    "INFO": "#b9c3cf",
}

DEVICE_CATALOG = [
    ("ROUTER", "Router", "#4d7aa1"),
    ("SWITCH", "Switch", "#4b7996"),
    ("HUB", "Hub", "#a86c48"),
    ("REMOTE_ACCESS_POINT", "Access Point", "#6f5ea3"),
    ("DHCP_SERVER", "DHCP Sunucu", "#3d7a67"),
    ("DNS_SERVER", "DNS Sunucu", "#4e5799"),
    ("CLIENT", "PC (İstemci)", "#4a5568"),
]


def get_cable_category(cable_type: str) -> str:
    if cable_type == "WLAN":
        return "WLAN"
    for category, items in cable.CABLE_TYPES.items():
        if cable_type in items:
            return category
    return "COPPER"


def _frame_color_and_tag(frame) -> Tuple[str, str]:
    payload = frame.payload
    if frame.ether_type == "ARP" and hasattr(payload, "operation"):
        return "#d97706", f"ARP {payload.operation[:3]}"
    if frame.ether_type == "IGMP":
        return "#db2777", "IGMP"
    if hasattr(payload, "protocol"):
        inner = payload.payload
        if payload.protocol == "DHCP" and hasattr(inner, "message_type"):
            return "#059669", f"DHCP {inner.message_type}"
        if payload.protocol == "DNS" and hasattr(inner, "query_type"):
            return "#7c3aed", f"DNS {'Q' if inner.query_type == 'QUERY' else 'R'}"
    if frame.transmission_type == "MULTICAST":
        return "#db2777", "MCAST"
    if frame.transmission_type == "BROADCAST":
        return "#0891b2", "BCAST"
    return "#2563eb", "UNICAST"


class PacketTracerSimulatorGUI:
    """
    NetworkSimulator tabanli, Cisco Packet Tracer gorunumlu, akici animasyonlu,
    suruklenebilir ve olceklenebilir etkilesimli ag simulasyonu arayuzu.
    """

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Disco Packet Tracer")
        self.root.geometry("1460x880")
        self.root.minsize(1020, 680)
        self.root.configure(bg="#e6ebf0")

        # Çekirdek simülasyon durumu
        self.simulator = NetworkSimulator()
        self.devices: List[object] = []
        self.device_map: Dict[str, object] = {}
        self.positions: Dict[str, List[float]] = {}
        self.link_records: List[dict] = []
        self.device_counters: Dict[str, int] = {}
        self.link_subnet_counter = 1

        # Tuval görünüm (Pan & Zoom)
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._pan_start: Optional[Tuple[int, int, float, float]] = None
        self._right_pan_moved = False
        self._last_canvas_size: Optional[Tuple[int, int]] = None
        self._last_algo_results: Optional[dict] = None

        # Etkileşim modu: SELECT, ADD_DEVICE, CONNECT, DELETE_LINK, DELETE_DEVICE, SEND_PDU
        self.tool_mode = tk.StringVar(value="SELECT")
        self.pending_add_type: Optional[str] = None
        self.pending_connect_src: Optional[str] = None
        self.pending_pdu_src: Optional[str] = None
        self.dragging_node: Optional[str] = None
        self.selected_device_name: Optional[str] = None
        self._floating_windows: List[Tuple[tk.Toplevel, object, ttk.Frame]] = []

        # Panel görünürlüğü
        self.left_visible = True
        self.right_visible = True
        self.bottom_visible = True
        self.is_fullscreen = False

        # Akıcı 60 FPS simülasyon & animasyon durumu
        self.is_running = False
        self._loop_after_id: Optional[str] = None
        self._anim_after_id: Optional[str] = None
        self._active_animations: List[dict] = []
        self._anim_start_time: float = 0.0
        self._anim_duration_s: float = 0.65
        self.speed_var = tk.IntVar(value=900)  # ms per tick

        # Yönlendirme & karşılaştırma
        self.highlighted_path: List[str] = []
        self.active_algorithm = tk.StringVar(value="DIJKSTRA")
        self.src_router_var = tk.StringVar()
        self.dst_router_var = tk.StringVar()

        # Trafik gönderici
        self.tx_src_var = tk.StringVar()
        self.tx_dst_var = tk.StringVar()
        self.tx_type_var = tk.StringVar(value="UNICAST")
        self.tx_payload_var = tk.StringVar(value="Merhaba Ağ!")

        # Kablo seçimi
        self.category_var = tk.StringVar(value="COPPER")
        self.cable_var = tk.StringVar(value="CAT6")
        self.distance_var = tk.StringVar(value="50")
        self.cable_hint_var = tk.StringVar(value="")

        # Log filtresi ve durum çubukları
        self.log_filter_var = tk.StringVar(value="ALL")
        self.tick_badge_var = tk.StringVar(value="Tick: 0 | Kuyruk: 0")
        self.zoom_badge_var = tk.StringVar(value="100%")
        self.status_var = tk.StringVar(value="Hazır.")
        self._prop_scroll_active = False

        self._configure_styles()
        self._build_layout()
        self._bind_shortcuts()
        self._load_sample_topology()

    # ------------------------------------------------------------------ #
    # Stiller ve Ana Yerleşim
    # ------------------------------------------------------------------ #
    def _configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("TFrame", background="#f2f5f8")
        style.configure("Card.TFrame", background="#fbfcfd")
        style.configure("Toolbar.TFrame", background="#2d3748")
        style.configure("TLabel", background="#f2f5f8", foreground="#334155", font=("Segoe UI", 9))
        style.configure("Muted.TLabel", background="#f2f5f8", foreground="#64748b", font=("Segoe UI", 8))
        style.configure("Title.TLabel", background="#2d3748", foreground="#eef2f6", font=("Segoe UI", 10, "bold"))
        style.configure("Badge.TLabel", background="#3b4759", foreground="#93c5fd", font=("Consolas", 9, "bold"), padding=(6, 2))
        style.configure("SubTitle.TLabel", background="#f2f5f8", foreground="#3b6e96", font=("Segoe UI", 9, "bold"))
        style.configure("TLabelframe", background="#f2f5f8", foreground="#334155")
        style.configure("TLabelframe.Label", background="#f2f5f8", foreground="#3b6e96", font=("Segoe UI", 9, "bold"))

        style.configure("Tool.TButton", background="#3b4759", foreground="#e2e8f0", font=("Segoe UI", 8, "bold"), padding=(8, 4))
        style.map("Tool.TButton", background=[("active", "#4a5568")])

        style.configure("ActiveTool.TButton", background="#3b82b6", foreground="#ffffff", font=("Segoe UI", 8, "bold"), padding=(8, 4))
        style.map("ActiveTool.TButton", background=[("active", "#2f6f9e")])

        style.configure("Primary.TButton", background="#4884b0", foreground="#ffffff", font=("Segoe UI", 8, "bold"), padding=(8, 4))
        style.map("Primary.TButton", background=[("active", "#3a6e94")])

        style.configure("Success.TButton", background="#3d9970", foreground="#ffffff", font=("Segoe UI", 8, "bold"), padding=(8, 4))
        style.map("Success.TButton", background=[("active", "#32805d")])

        style.configure("Warning.TButton", background="#d68a38", foreground="#ffffff", font=("Segoe UI", 8, "bold"), padding=(8, 4))
        style.map("Warning.TButton", background=[("active", "#b8742b")])

        style.configure("Danger.TButton", background="#c95b5b", foreground="#ffffff", font=("Segoe UI", 8, "bold"), padding=(8, 4))
        style.map("Danger.TButton", background=[("active", "#ad4949")])

        style.configure("TNotebook", background="#dde3ea")
        style.configure("TNotebook.Tab", background="#dde3ea", foreground="#334155", padding=(10, 5), font=("Segoe UI", 8, "bold"))
        style.map("TNotebook.Tab", background=[("selected", "#f2f5f8")], foreground=[("selected", "#3b6e96")])

        style.configure("Treeview", background="#fbfcfd", foreground="#334155", fieldbackground="#fbfcfd", rowheight=22, font=("Consolas", 8))
        style.configure("Treeview.Heading", background="#e6ebf0", foreground="#334155", font=("Segoe UI", 8, "bold"))

    def _build_layout(self):
        # 1. Üst Araç Çubuğu
        toolbar = ttk.Frame(self.root, style="Toolbar.TFrame", padding=(10, 6))
        toolbar.pack(fill=tk.X, side=tk.TOP)

        self.mode_buttons = {}
        mode_defs = [
            ("SELECT", "🖱 Seç / Taşı"),
            ("CONNECT", "⚡ Bağla"),
            ("DELETE_LINK", "✂ Kablo Kes"),
            ("DELETE_DEVICE", "🗑 Cihaz Sil"),
            ("SEND_PDU", "✉ PDU Gönder"),
        ]
        for mode_key, label in mode_defs:
            btn = ttk.Button(
                toolbar,
                text=label,
                style="ActiveTool.TButton" if mode_key == "SELECT" else "Tool.TButton",
                command=lambda m=mode_key: self._set_mode(m),
            )
            btn.pack(side=tk.LEFT, padx=2)
            self.mode_buttons[mode_key] = btn

        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)

        # Simülasyon Kontrolleri
        self.btn_play = ttk.Button(toolbar, text="▶ Başlat", style="Success.TButton", command=self.toggle_play)
        self.btn_play.pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="⏭ 1 Adım", style="Tool.TButton", command=self.step_once).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="⏹ Sıfırla", style="Tool.TButton", command=self.reset_simulation).pack(side=tk.LEFT, padx=2)

        ttk.Label(toolbar, text="Hız:", style="Title.TLabel").pack(side=tk.LEFT, padx=(8, 3))
        ttk.Scale(toolbar, from_=1800, to=250, variable=self.speed_var, orient=tk.HORIZONTAL, length=85).pack(side=tk.LEFT, padx=2)
        ttk.Label(toolbar, textvariable=self.tick_badge_var, style="Badge.TLabel").pack(side=tk.LEFT, padx=(8, 4))

        # Sağ tarafta Panel & Zoom & Görünüm Kontrolleri
        ttk.Button(toolbar, text="Tam Ekran", style="Tool.TButton", command=self.toggle_fullscreen).pack(side=tk.RIGHT, padx=2)
        self.btn_toggle_bottom = ttk.Button(toolbar, text="▾ Çıktı", style="ActiveTool.TButton", command=self.toggle_bottom_panel)
        self.btn_toggle_bottom.pack(side=tk.RIGHT, padx=2)
        self.btn_toggle_right = ttk.Button(toolbar, text="▸ Özellikler", style="ActiveTool.TButton", command=self.toggle_right_panel)
        self.btn_toggle_right.pack(side=tk.RIGHT, padx=2)
        self.btn_toggle_left = ttk.Button(toolbar, text="◂ Cihazlar", style="ActiveTool.TButton", command=self.toggle_left_panel)
        self.btn_toggle_left.pack(side=tk.RIGHT, padx=2)

        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.RIGHT, fill=tk.Y, padx=6)
        ttk.Button(toolbar, text="↺ Örnek Ağ", style="Tool.TButton", command=self._load_sample_topology).pack(side=tk.RIGHT, padx=2)
        ttk.Button(toolbar, text="Sığdır", style="Tool.TButton", command=self.fit_to_screen).pack(side=tk.RIGHT, padx=2)
        ttk.Button(toolbar, text="+", style="Tool.TButton", width=2, command=lambda: self._zoom_by(1.15)).pack(side=tk.RIGHT, padx=1)
        ttk.Label(toolbar, textvariable=self.zoom_badge_var, style="Badge.TLabel").pack(side=tk.RIGHT, padx=2)
        ttk.Button(toolbar, text="-", style="Tool.TButton", width=2, command=lambda: self._zoom_by(1 / 1.15)).pack(side=tk.RIGHT, padx=1)

        # 2. Alt Durum Çubuğu
        status_bar = tk.Label(
            self.root,
            textvariable=self.status_var,
            bg="#2d3748",
            fg="#e2e8f0",
            anchor="w",
            padx=12,
            pady=4,
            font=("Segoe UI", 9),
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        # 3. Ana Paned Alan
        self.v_pane = tk.PanedWindow(self.root, orient=tk.VERTICAL, bg="#cbd5e1", sashwidth=5, bd=0)
        self.v_pane.pack(fill=tk.BOTH, expand=True)

        self.h_pane = tk.PanedWindow(self.v_pane, orient=tk.HORIZONTAL, bg="#cbd5e1", sashwidth=5, bd=0)
        self.v_pane.add(self.h_pane, minsize=400, stretch="always")

        self.left_panel = ttk.Frame(self.h_pane, padding=8)
        self._build_left_panel(self.left_panel)
        self.h_pane.add(self.left_panel, minsize=215, width=235)

        self.center_panel = ttk.Frame(self.h_pane)
        self.h_pane.add(self.center_panel, minsize=460, stretch="always")
        self._build_canvas_area(self.center_panel)

        self.right_panel = ttk.Frame(self.h_pane, padding=6)
        self._build_right_panel(self.right_panel)
        self.h_pane.add(self.right_panel, minsize=400, width=455)

        self.bottom_panel = ttk.Frame(self.v_pane, padding=(8, 4))
        self._build_bottom_panel(self.bottom_panel)
        self.v_pane.add(self.bottom_panel, minsize=135, height=185)

    def _build_left_panel(self, parent):
        dev_box = ttk.LabelFrame(parent, text=" Cihaz Paleti ", padding=6)
        dev_box.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(dev_box, text="Seçip haritaya tıklayın:", style="Muted.TLabel").pack(anchor="w", pady=(0, 4))

        for dtype, label, color in DEVICE_CATALOG:
            btn = tk.Button(
                dev_box,
                text=f"  +  {label}",
                bg="#fbfcfd",
                fg=color,
                activebackground="#e8eff6",
                relief=tk.FLAT,
                highlightbackground="#d5dde6",
                highlightthickness=1,
                font=("Segoe UI", 8, "bold"),
                anchor="w",
                padx=6,
                pady=5,
                cursor="hand2",
                command=lambda t=dtype: self._start_add_device(t),
            )
            btn.pack(fill=tk.X, pady=2)

        cable_box = ttk.LabelFrame(parent, text=" Kablo / Bağlantı ", padding=6)
        cable_box.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(cable_box, text="Kategori:").pack(anchor="w")
        self.cat_combo = ttk.Combobox(
            cable_box,
            textvariable=self.category_var,
            values=list(cable.CABLE_TYPES.keys()),
            state="readonly",
        )
        self.cat_combo.pack(fill=tk.X, pady=(1, 4))
        self.cat_combo.bind("<<ComboboxSelected>>", self._on_category_change)

        ttk.Label(cable_box, text="Kablo Türü:").pack(anchor="w")
        self.cable_combo = ttk.Combobox(cable_box, textvariable=self.cable_var, state="readonly")
        self.cable_combo.pack(fill=tk.X, pady=(1, 4))
        self.cable_combo.bind("<<ComboboxSelected>>", self._update_cable_hint)

        ttk.Label(cable_box, text="Mesafe (m):").pack(anchor="w")
        dist_entry = ttk.Entry(cable_box, textvariable=self.distance_var)
        dist_entry.pack(fill=tk.X, pady=(1, 4))
        dist_entry.bind("<KeyRelease>", self._update_cable_hint)

        ttk.Label(
            cable_box,
            textvariable=self.cable_hint_var,
            foreground="#0369a1",
            font=("Segoe UI", 8, "bold"),
            wraplength=195,
        ).pack(anchor="w")
        self._on_category_change()

        helper_box = ttk.LabelFrame(parent, text=" Hızlı İşlemler ", padding=6)
        helper_box.pack(fill=tk.X)
        ttk.Button(helper_box, text="⚡ Tüm İstemcilere DHCP", command=self._trigger_all_dhcp_and_run).pack(fill=tk.X, pady=2)
        ttk.Button(helper_box, text="🧭 Rotaları Güncelle", command=self.recalculate_routes_and_compare).pack(fill=tk.X, pady=2)
        ttk.Button(helper_box, text="🧹 Tuvali Temizle", style="Danger.TButton", command=self._clear_topology).pack(fill=tk.X, pady=2)

    def _build_canvas_area(self, parent):
        border = tk.Frame(parent, bg="#d5dde6", bd=1)
        border.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(border, bg="#f5f7fa", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.canvas.bind("<ButtonPress-1>", self._on_canvas_left_down)
        self.canvas.bind("<B1-Motion>", self._on_canvas_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_left_up)
        self.canvas.bind("<Double-Button-1>", self._on_canvas_double_click)

        # Sağ tık: sürüklenirse Pan, sabit tıklanırsa cihaz menüsü
        self.canvas.bind("<ButtonPress-3>", self._on_right_press)
        self.canvas.bind("<B3-Motion>", self._on_right_drag)
        self.canvas.bind("<ButtonRelease-3>", self._on_right_release)

        # Orta tuş ile Pan
        self.canvas.bind("<ButtonPress-2>", self._on_pan_start)
        self.canvas.bind("<B2-Motion>", self._on_pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self._on_pan_end)

        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

    def _build_right_panel(self, parent):
        self.right_tabs = ttk.Notebook(parent)
        self.right_tabs.pack(fill=tk.BOTH, expand=True)

        self.tab_props = ttk.Frame(self.right_tabs, padding=8)
        self.right_tabs.add(self.tab_props, text=" Cihaz Özellikleri ")
        self._build_properties_tab(self.tab_props)

        self.tab_algos = ttk.Frame(self.right_tabs, padding=8)
        self.right_tabs.add(self.tab_algos, text=" Algoritmalar ")
        self._build_algorithms_tab(self.tab_algos)

        self.tab_tx = ttk.Frame(self.right_tabs, padding=8)
        self.right_tabs.add(self.tab_tx, text=" Paket Gönder ")
        self._build_traffic_tab(self.tab_tx)

    def _build_properties_tab(self, parent):
        header = ttk.Frame(parent)
        header.pack(fill=tk.X, pady=(0, 6))
        self.prop_title_var = tk.StringVar(value="Bir cihaz seçin")
        ttk.Label(header, textvariable=self.prop_title_var, style="SubTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(header, text="Ayrı Pencerede Aç", command=self._open_floating_device_window).pack(side=tk.RIGHT)

        self.prop_scroll_canvas = tk.Canvas(parent, bg="#f2f5f8", highlightthickness=0)
        prop_vscroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self.prop_scroll_canvas.yview)
        self.prop_inner = ttk.Frame(self.prop_scroll_canvas)

        self.prop_inner.bind(
            "<Configure>",
            lambda _e: self.prop_scroll_canvas.configure(scrollregion=self.prop_scroll_canvas.bbox("all")),
        )
        self._prop_win_id = self.prop_scroll_canvas.create_window((0, 0), window=self.prop_inner, anchor="nw")
        self.prop_scroll_canvas.bind(
            "<Configure>",
            lambda e: self.prop_scroll_canvas.itemconfigure(self._prop_win_id, width=e.width),
        )
        self.prop_scroll_canvas.configure(yscrollcommand=prop_vscroll.set)
        self.prop_scroll_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        prop_vscroll.pack(side=tk.RIGHT, fill=tk.Y)

        def _on_prop_wheel(event):
            self.prop_scroll_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self.prop_scroll_canvas.bind("<Enter>", lambda _e: self.prop_scroll_canvas.bind_all("<MouseWheel>", _on_prop_wheel))
        self.prop_scroll_canvas.bind("<Leave>", lambda _e: self.prop_scroll_canvas.unbind_all("<MouseWheel>"))

    def _build_algorithms_tab(self, parent):
        ctrl = ttk.LabelFrame(parent, text=" Rota Hesaplama ", padding=6)
        ctrl.pack(fill=tk.X, pady=(0, 6))

        grid = ttk.Frame(ctrl)
        grid.pack(fill=tk.X)
        ttk.Label(grid, text="Kaynak Router:").grid(row=0, column=0, sticky="w", padx=3, pady=2)
        self.src_router_combo = ttk.Combobox(grid, textvariable=self.src_router_var, state="readonly", width=10)
        self.src_router_combo.grid(row=0, column=1, padx=3, pady=2, sticky="ew")

        ttk.Label(grid, text="Hedef Router:").grid(row=0, column=2, sticky="w", padx=3, pady=2)
        self.dst_router_combo = ttk.Combobox(grid, textvariable=self.dst_router_var, state="readonly", width=10)
        self.dst_router_combo.grid(row=0, column=3, padx=3, pady=2, sticky="ew")

        ttk.Label(grid, text="Aktif Algoritma:").grid(row=1, column=0, sticky="w", padx=3, pady=2)
        ttk.Combobox(
            grid,
            textvariable=self.active_algorithm,
            values=["DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"],
            state="readonly",
        ).grid(row=1, column=1, columnspan=3, padx=3, pady=2, sticky="ew")

        ttk.Button(
            ctrl,
            text="En Kısa Yolu Hesapla & Karşılaştır",
            style="Primary.TButton",
            command=self.recalculate_routes_and_compare,
        ).pack(fill=tk.X, pady=(6, 0))

        self.algo_banner = tk.Label(
            parent,
            text="Router çifti seçip hesaplama yapın.",
            bg="#ebf5ef",
            fg="#2c5e47",
            font=("Segoe UI", 9, "bold"),
            justify=tk.LEFT,
            anchor="w",
            padx=8,
            pady=6,
            relief=tk.SOLID,
            bd=1,
            wraplength=390,
        )
        self.algo_banner.pack(fill=tk.X, pady=(0, 6))
        parent.bind("<Configure>", lambda e: self.algo_banner.configure(wraplength=max(220, e.width - 28)))

        cols = ("algo", "path", "cost", "hops", "time", "all_time", "complexity", "ops")
        tree_wrap = ttk.Frame(parent)
        tree_wrap.pack(fill=tk.X, pady=(0, 6))
        self.comp_tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", height=3)
        for col, title, w in (
            ("algo", "Algoritma", 96),
            ("path", "Güzergâh", 150),
            ("cost", "Maliyet", 54),
            ("hops", "Hop", 34),
            ("time", "Tek(ms)", 64),
            ("all_time", "TümAğ(ms)", 70),
            ("complexity", "Karmaşıklık", 74),
            ("ops", "İşlem(~)", 58),
        ):
            self.comp_tree.heading(col, text=title)
            self.comp_tree.column(col, width=w, minwidth=w, stretch=(col == "path"), anchor="w" if col in ("algo", "path") else "center")
        comp_xs = ttk.Scrollbar(tree_wrap, orient=tk.HORIZONTAL, command=self.comp_tree.xview)
        self.comp_tree.configure(xscrollcommand=comp_xs.set)
        self.comp_tree.pack(fill=tk.X)
        comp_xs.pack(fill=tk.X)

        ttk.Label(parent, text="Süre Karşılaştırması: Tek Çift vs Tüm Ağ (ms):", style="SubTitle.TLabel").pack(anchor="w")
        self.chart_canvas = tk.Canvas(parent, bg="#fbfcfd", height=156, highlightbackground="#d5dde6", highlightthickness=1)
        self.chart_canvas.pack(fill=tk.X, pady=(2, 6))
        self.chart_canvas.bind("<Configure>", lambda _e: self._redraw_cached_bar_chart())

        notes_wrap = ttk.Frame(parent)
        notes_wrap.pack(fill=tk.BOTH, expand=True)
        self.algo_notes = tk.Text(notes_wrap, height=7, bg="#fbfcfd", fg="#334155", font=("Consolas", 8), relief=tk.SOLID, bd=1, wrap=tk.WORD)
        notes_ys = ttk.Scrollbar(notes_wrap, orient=tk.VERTICAL, command=self.algo_notes.yview)
        self.algo_notes.configure(yscrollcommand=notes_ys.set)
        self.algo_notes.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        notes_ys.pack(side=tk.RIGHT, fill=tk.Y)

    def _build_traffic_tab(self, parent):
        box = ttk.LabelFrame(parent, text=" Paket / Protokol Oluştur ", padding=8)
        box.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(box, text="Kaynak Cihaz:").pack(anchor="w")
        self.tx_src_combo = ttk.Combobox(box, textvariable=self.tx_src_var, state="readonly")
        self.tx_src_combo.pack(fill=tk.X, pady=(1, 5))

        ttk.Label(box, text="İletim Türü:").pack(anchor="w")
        tx_type_combo = ttk.Combobox(
            box,
            textvariable=self.tx_type_var,
            values=["UNICAST", "MULTICAST", "BROADCAST", "ARP_REQUEST", "DNS_QUERY", "DHCP_DISCOVER"],
            state="readonly",
        )
        tx_type_combo.pack(fill=tk.X, pady=(1, 5))
        tx_type_combo.bind("<<ComboboxSelected>>", self._on_tx_type_change)

        ttk.Label(box, text="Hedef (IP / Domain / Multicast IP):").pack(anchor="w")
        self.tx_dst_combo = ttk.Combobox(box, textvariable=self.tx_dst_var)
        self.tx_dst_combo.pack(fill=tk.X, pady=(1, 5))

        ttk.Label(box, text="Veri (Payload):").pack(anchor="w")
        ttk.Entry(box, textvariable=self.tx_payload_var).pack(fill=tk.X, pady=(1, 8))

        btns = ttk.Frame(box)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="▶ Gönder & Çalıştır", style="Success.TButton", command=lambda: self._send_custom_traffic(auto_play=True)).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        ttk.Button(btns, text="⏭ Kuyruğa Ekle", style="Primary.TButton", command=lambda: self._send_custom_traffic(auto_play=False)).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0)
        )

        hint_box = ttk.LabelFrame(parent, text=" Kullanım İpuçları ", padding=8)
        hint_box.pack(fill=tk.X)
        ttk.Label(
            hint_box,
            text=(
                "• Haritada sağ tık ile cihaza özel menüyü açabilir (tekil DORA dahil) veya sürükleyerek haritayı kaydırabilirsiniz.\n"
                "• Fare tekerleği ile haritayı yakınlaştırıp uzaklaştırabilirsiniz.\n"
                "• Router özelliklerinden DHCP ve DNS görevlerini açıp kapatabilir, DNS kayıtları ekleyebilirsiniz.\n"
                "• İstemci seçerek sadece o cihaz için DORA (DHCP) başlatabilirsiniz."
            ),
            wraplength=390,
            justify=tk.LEFT,
        ).pack(anchor="w")

    def _build_bottom_panel(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill=tk.X, pady=(0, 3))
        ttk.Label(bar, text="Çıktı & Simülasyon Günlüğü (NetworkSimulator)", style="SubTitle.TLabel").pack(side=tk.LEFT)

        ttk.Button(bar, text="Temizle", command=self._clear_log).pack(side=tk.RIGHT, padx=(4, 0))
        filter_combo = ttk.Combobox(
            bar,
            textvariable=self.log_filter_var,
            values=["ALL", "FRAMES", "EVENTS", "DROPPED"],
            state="readonly",
            width=10,
        )
        filter_combo.pack(side=tk.RIGHT, padx=4)
        filter_combo.bind("<<ComboboxSelected>>", lambda _e: self._rerender_logs())
        ttk.Label(bar, text="Filtre:").pack(side=tk.RIGHT)

        text_frame = ttk.Frame(parent)
        text_frame.pack(fill=tk.BOTH, expand=True)

        self.log_text = tk.Text(
            text_frame,
            bg="#232b36",
            fg="#d6dde6",
            font=("Consolas", 9),
            relief=tk.FLAT,
            padx=8,
            pady=6,
            wrap=tk.WORD,
            state=tk.DISABLED,
        )
        scroll = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        for tag, color in SIM_LOG_COLORS.items():
            self.log_text.tag_configure(tag, foreground=color)

    def _bind_shortcuts(self):
        self.root.bind("<Escape>", lambda _e: self._set_mode("SELECT"))
        self.root.bind("<F11>", lambda _e: self.toggle_fullscreen())
        self.root.bind("<Control-0>", lambda _e: self.fit_to_screen())

    # ------------------------------------------------------------------ #
    # Panel Aç/Kapat & Tam Ekran
    # ------------------------------------------------------------------ #
    def toggle_left_panel(self):
        if self.left_visible:
            self.h_pane.forget(self.left_panel)
            self.left_visible = False
            self.btn_toggle_left.configure(style="Tool.TButton")
        else:
            panes = self.h_pane.panes()
            if str(self.center_panel) in panes:
                self.h_pane.add(self.left_panel, before=self.center_panel, minsize=215, width=235)
            else:
                self.h_pane.add(self.left_panel, minsize=215, width=235)
            self.left_visible = True
            self.btn_toggle_left.configure(style="ActiveTool.TButton")

    def toggle_right_panel(self):
        if self.right_visible:
            self.h_pane.forget(self.right_panel)
            self.right_visible = False
            self.btn_toggle_right.configure(style="Tool.TButton")
        else:
            self.h_pane.add(self.right_panel, minsize=400, width=455)
            self.right_visible = True
            self.btn_toggle_right.configure(style="ActiveTool.TButton")

    def toggle_bottom_panel(self):
        if self.bottom_visible:
            self.v_pane.forget(self.bottom_panel)
            self.bottom_visible = False
            self.btn_toggle_bottom.configure(style="Tool.TButton")
        else:
            self.v_pane.add(self.bottom_panel, minsize=135, height=185)
            self.bottom_visible = True
            self.btn_toggle_bottom.configure(style="ActiveTool.TButton")

    def toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        self.root.attributes("-fullscreen", self.is_fullscreen)

    # ------------------------------------------------------------------ #
    # Dünya <-> Ekran Koordinatları (Pan & Zoom)
    # ------------------------------------------------------------------ #
    def world_to_screen(self, wx: float, wy: float) -> Tuple[float, float]:
        return wx * self.zoom + self.pan_x, wy * self.zoom + self.pan_y

    def screen_to_world(self, sx: float, sy: float) -> Tuple[float, float]:
        return (sx - self.pan_x) / self.zoom, (sy - self.pan_y) / self.zoom

    def _zoom_by(self, factor: float, center_sx: Optional[float] = None, center_sy: Optional[float] = None):
        new_zoom = max(0.35, min(2.6, self.zoom * factor))
        if abs(new_zoom - self.zoom) < 1e-4:
            return
        if center_sx is None or center_sy is None:
            center_sx = max(self.canvas.winfo_width(), 600) / 2
            center_sy = max(self.canvas.winfo_height(), 400) / 2
        wx, wy = self.screen_to_world(center_sx, center_sy)
        self.zoom = new_zoom
        self.pan_x = center_sx - wx * self.zoom
        self.pan_y = center_sy - wy * self.zoom
        self.zoom_badge_var.set(f"{int(round(self.zoom * 100))}%")
        self._draw_workspace()

    def _on_mouse_wheel(self, event):
        factor = 1.12 if event.delta > 0 else (1 / 1.12)
        self._zoom_by(factor, event.x, event.y)

    def _on_pan_start(self, event):
        self._pan_start = (event.x, event.y, self.pan_x, self.pan_y)
        self.canvas.configure(cursor="fleur")

    def _on_pan_drag(self, event):
        if self._pan_start is None:
            return
        sx, sy, px0, py0 = self._pan_start
        self.pan_x = px0 + (event.x - sx)
        self.pan_y = py0 + (event.y - sy)
        self._draw_workspace()

    def _on_pan_end(self, _event):
        self._pan_start = None
        self._restore_cursor()

    def _on_right_press(self, event):
        self._right_pan_moved = False
        self._on_pan_start(event)

    def _on_right_drag(self, event):
        if self._pan_start is not None:
            sx, sy, _, _ = self._pan_start
            if math.hypot(event.x - sx, event.y - sy) > 4:
                self._right_pan_moved = True
        self._on_pan_drag(event)

    def _on_right_release(self, event):
        moved = self._right_pan_moved
        self._on_pan_end(event)
        if not moved:
            hit = self._find_device_at(event.x, event.y)
            if hit:
                self._show_device_context_menu(hit, event.x_root, event.y_root)

    def _on_canvas_configure(self, event):
        new_w, new_h = max(event.width, 1), max(event.height, 1)
        if self._last_canvas_size is not None:
            old_w, old_h = self._last_canvas_size
            self.pan_x += (new_w - old_w) / 2.0
            self.pan_y += (new_h - old_h) / 2.0
        self._last_canvas_size = (new_w, new_h)
        self._draw_workspace()

    def fit_to_screen(self):
        if not self.positions:
            self.zoom = 1.0
            self.pan_x = 0.0
            self.pan_y = 0.0
            self.zoom_badge_var.set("100%")
            self._draw_workspace()
            return
        xs = [p[0] for p in self.positions.values()]
        ys = [p[1] for p in self.positions.values()]
        min_x, max_x = min(xs) - 100, max(xs) + 100
        min_y, max_y = min(ys) - 90, max(ys) + 100
        cw = max(self.canvas.winfo_width(), 640)
        ch = max(self.canvas.winfo_height(), 420)
        span_x = max(max_x - min_x, 120)
        span_y = max(max_y - min_y, 120)
        self.zoom = max(0.4, min(1.7, min(cw / span_x, ch / span_y) * 0.90))
        cx = (min_x + max_x) / 2
        cy = (min_y + max_y) / 2
        self.pan_x = cw / 2 - cx * self.zoom
        self.pan_y = ch / 2 - cy * self.zoom
        self.zoom_badge_var.set(f"{int(round(self.zoom * 100))}%")
        self._draw_workspace()

    # ------------------------------------------------------------------ #
    # Mod Yönetimi & Sağ Tık Bağlam Menüsü
    # ------------------------------------------------------------------ #
    def _set_mode(self, mode: str):
        self.tool_mode.set(mode)
        if mode != "ADD_DEVICE":
            self.pending_add_type = None
        self.pending_connect_src = None
        self.pending_pdu_src = None

        for key, btn in self.mode_buttons.items():
            btn.configure(style="ActiveTool.TButton" if key == mode else "Tool.TButton")

        self._restore_cursor()
        msgs = {
            "SELECT": "Seç / Taşı: Cihaz seçin, sürükleyin veya sağ tıklayın; boş alanda sürükleyerek haritayı kaydırın.",
            "CONNECT": "Bağla: Kablo/mesafe seçip sırayla iki cihaza tıklayın.",
            "DELETE_LINK": "Kablo Kes: Silmek istediğiniz bağlantının üzerine tıklayın.",
            "DELETE_DEVICE": "Cihaz Sil: Haritadan kaldırmak istediğiniz cihaza tıklayın.",
            "SEND_PDU": "PDU Gönder: Kaynak ve hedef cihaza sırayla tıklayın.",
            "ADD_DEVICE": f"Cihaz Ekle ({self.pending_add_type}): Haritada yerleştirmek istediğiniz noktaya tıklayın.",
        }
        self.status_var.set(msgs.get(mode, "Hazır."))
        self._draw_workspace()

    def _restore_cursor(self):
        mode = self.tool_mode.get()
        cursors = {
            "SELECT": "arrow",
            "CONNECT": "crosshair",
            "ADD_DEVICE": "plus",
            "DELETE_LINK": "X_cursor",
            "DELETE_DEVICE": "X_cursor",
            "SEND_PDU": "hand2",
        }
        self.canvas.configure(cursor=cursors.get(mode, "arrow"))

    def _start_add_device(self, device_type: str):
        self.pending_add_type = device_type
        self._set_mode("ADD_DEVICE")

    def _on_category_change(self, _event=None):
        cat = self.category_var.get()
        cables = list(cable.CABLE_TYPES.get(cat, {}).keys())
        self.cable_combo["values"] = cables
        if cables:
            self.cable_var.set(cables[0])
            self._update_cable_hint()

    def _update_cable_hint(self, _event=None):
        ctype = self.cable_var.get()
        speed = cable.get_cable_speed(ctype)
        max_d = cable.get_cable_max_distance(ctype)
        if speed is not None and max_d is not None:
            try:
                dist = float(self.distance_var.get())
                cost = cable.calculate_cable_cost(ctype, dist)
                self.cable_hint_var.set(f"{speed} Mbps | Maks: {max_d}m | Maliyet: {cost}")
            except ValueError:
                self.cable_hint_var.set(f"{speed} Mbps | Maks: {max_d}m")

    def _show_device_context_menu(self, name: str, root_x: int, root_y: int):
        dev = self.device_map.get(name)
        if dev is None:
            return
        self.selected_device_name = name
        self._refresh_properties_view()
        self._draw_workspace()

        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label=f"⚙ {name} Özelliklerini Aç", command=self._open_floating_device_window)
        if dev.device_type == "CLIENT":
            menu.add_command(label="⚡ Bu Cihaz İçin DORA Başlat (Otomatik)", command=lambda: self.start_device_dora(dev, auto_play=True))
            menu.add_command(label="⏭ Bu Cihaz İçin DORA Başlat (Adım Adım)", command=lambda: self.start_device_dora(dev, auto_play=False))
        if dev.device_type == "ROUTER":
            dns_lbl = "🌐 Router DNS Kapat" if dev.dns_service is not None else "🌐 Router DNS Aç"
            menu.add_command(label=dns_lbl, command=lambda: self._toggle_router_dns_quick(dev))
        if dev.device_type in ("CLIENT", "ROUTER", "DNS_SERVER"):
            menu.add_command(label="✉ Bu Cihazdan Paket Gönder", command=lambda: self._start_pdu_from(name))
        menu.add_separator()
        pwr_lbl = "🔌 Cihazı Kapat" if dev.active else "🔌 Cihazı Aç"
        menu.add_command(label=pwr_lbl, command=lambda: self._toggle_device_power(dev))
        menu.add_command(label="🗑 Cihazı Sil", command=lambda: self._delete_device_and_redraw(name))
        try:
            menu.tk_popup(root_x, root_y)
        finally:
            menu.grab_release()

    def _start_pdu_from(self, name: str):
        self._set_mode("SEND_PDU")
        self.pending_pdu_src = name
        self.status_var.set(f"Kaynak seçildi ({name}). Hedef cihaza tıklayın...")
        self._draw_workspace()

    def _toggle_device_power(self, dev):
        if dev.active:
            dev.deactivate_all()
        else:
            dev.activate_all()
        self.recalculate_routes_and_compare()
        self._refresh_properties_view()
        self._draw_workspace()

    def _toggle_router_dns_quick(self, router_dev):
        if router_dev.dns_service is not None:
            router_dev.disable_dns()
            self._log_info(f"{router_dev.name}: Router DNS hizmeti kapatıldı.")
        else:
            router_dev.enable_dns()
            self._log_info(f"{router_dev.name}: Router DNS hizmeti açıldı.")
        self._refresh_device_selectors()
        self._refresh_properties_view()

    def _delete_device_and_redraw(self, name: str):
        self._delete_device(name)
        self._draw_workspace()

    # ------------------------------------------------------------------ #
    # Cihaz ve Bağlantı Yönetimi
    # ------------------------------------------------------------------ #
    def _next_device_name(self, device_type: str) -> str:
        prefixes = {
            "ROUTER": "R",
            "SWITCH": "SW",
            "HUB": "Hub",
            "REMOTE_ACCESS_POINT": "AP",
            "DHCP_SERVER": "DHCP",
            "DNS_SERVER": "DNS",
            "CLIENT": "PC",
        }
        prefix = prefixes.get(device_type, "DEV")
        idx = self.device_counters.get(device_type, 0)
        while True:
            name = f"{prefix}{idx}"
            idx += 1
            if name not in self.device_map:
                self.device_counters[device_type] = idx
                return name

    def _create_device(self, device_type: str, wx: float, wy: float, name: Optional[str] = None):
        if name is None:
            name = self._next_device_name(device_type)
        if device_type == "ROUTER":
            dev = Router(name, port_count=8)
        elif device_type == "SWITCH":
            dev = Switch(name, port_count=8)
        elif device_type == "HUB":
            dev = Hub(name, port_count=8)
        elif device_type == "REMOTE_ACCESS_POINT":
            dev = RemoteAccessPoint(name, ssid="NetSimWiFi", ethernet_ports=4, wlan_ports=8)
        elif device_type == "DHCP_SERVER":
            dev = DHCPServer(name)
        elif device_type == "DNS_SERVER":
            dev = DNSServer(name)
        elif device_type == "CLIENT":
            dev = Client(name)
        else:
            raise ValueError(f"Desteklenmeyen cihaz tipi: {device_type}")

        self.devices.append(dev)
        self.device_map[dev.name] = dev
        self.positions[dev.name] = [wx, wy]
        self.simulator.add_device(dev)
        self._refresh_device_selectors()
        return dev

    def _delete_device(self, name: str):
        dev = self.device_map.get(name)
        if dev is None:
            return
        for rec in [r for r in self.link_records if r["d1"] == name or r["d2"] == name]:
            self._disconnect_link_record(rec)

        self.devices.remove(dev)
        del self.device_map[name]
        del self.positions[name]
        if dev in self.simulator.devices:
            self.simulator.devices.remove(dev)

        if self.selected_device_name == name:
            self.selected_device_name = None
            self._refresh_properties_view()
        self._refresh_device_selectors()
        self.recalculate_routes_and_compare()
        self._log_info(f"Cihaz silindi: {name}")

    def _connect_devices(
        self,
        name_a: str,
        name_b: str,
        cable_type: str = "CAT6",
        distance: float = 10,
        auto_dhcp: bool = True,
        configure_router_p2p: bool = True,
    ):
        if name_a == name_b:
            raise ValueError("Bir cihaz kendisine bağlanamaz.")
        for rec in self.link_records:
            if {rec["d1"], rec["d2"]} == {name_a, name_b}:
                raise ValueError(f"{name_a} ile {name_b} arasında zaten bağlantı var.")

        dev_a = self.device_map[name_a]
        dev_b = self.device_map[name_b]

        is_wlan = (
            (dev_a.device_type == "CLIENT" and dev_b.device_type == "REMOTE_ACCESS_POINT")
            or (dev_b.device_type == "CLIENT" and dev_a.device_type == "REMOTE_ACCESS_POINT")
        )
        iface_type = "WLAN" if is_wlan else "ETHERNET"

        free_a = next((i for i in dev_a.network_interfaces.get(iface_type, []) if not i.link_up), None)
        free_b = next((i for i in dev_b.network_interfaces.get(iface_type, []) if not i.link_up), None)
        if free_a is None or free_b is None:
            raise ValueError(f"{name_a} veya {name_b} cihazında boş {iface_type} portu yok.")

        if not is_wlan:
            cable.calculate_cable_cost(cable_type, distance)

        ok = dev_a.connect_to(
            dev_b,
            interface_type=iface_type,
            auto_dhcp=auto_dhcp,
            cable_type=cable_type,
            distance=distance,
        )
        if not ok:
            raise ValueError("Bağlantı kurulamadı.")

        if configure_router_p2p and dev_a.device_type == "ROUTER" and dev_b.device_type == "ROUTER":
            sub_id = self.link_subnet_counter
            self.link_subnet_counter += 1
            oct2 = 16 + (sub_id // 250)
            oct3 = sub_id % 250
            dev_a.configure_interface(free_a.name, f"172.{oct2}.{oct3}.1", "255.255.255.252")
            dev_b.configure_interface(free_b.name, f"172.{oct2}.{oct3}.2", "255.255.255.252")

        self.link_records.append(
            {
                "d1": name_a,
                "d2": name_b,
                "if1": free_a,
                "if2": free_b,
                "cable_type": "WLAN" if is_wlan else cable_type,
                "distance": distance,
                "cost": free_a.cost,
            }
        )
        self._update_status_badges()

    def _disconnect_link_record(self, rec: dict):
        d1 = self.device_map.get(rec["d1"])
        d2 = self.device_map.get(rec["d2"])
        if1, if2 = rec["if1"], rec["if2"]

        if1.disconnect()
        if d1 and if1 in d1.linked_devices:
            del d1.linked_devices[if1]
            d1.update_connection_state()
        if d2 and if2 in d2.linked_devices:
            del d2.linked_devices[if2]
            d2.update_connection_state()

        for dev, iface in ((d1, if1), (d2, if2)):
            if dev is not None and dev.device_type == "ROUTER":
                dev.update_connected_route(iface.name, None, None)

        if rec in self.link_records:
            self.link_records.remove(rec)

    def _clear_topology(self):
        self._stop_loop()
        self._cancel_anim()
        self.devices.clear()
        self.device_map.clear()
        self.positions.clear()
        self.link_records.clear()
        self.device_counters.clear()
        self.highlighted_path.clear()
        self.selected_device_name = None
        self.link_subnet_counter = 1
        self.simulator = NetworkSimulator()
        self._refresh_device_selectors()
        self._refresh_properties_view()
        self._clear_log()
        self._update_status_badges()
        self._draw_workspace()

    def _load_sample_topology(self):
        self._clear_topology()

        # 8-Router Karmaşık Omurga (Çoklu Alternatif Yol & Farklı Kablo Maliyetleri)
        r1 = self._create_device("ROUTER", 310, 220, "R1")
        r2 = self._create_device("ROUTER", 460, 100, "R2")
        r3 = self._create_device("ROUTER", 460, 340, "R3")
        r4 = self._create_device("ROUTER", 610, 220, "R4")
        r5 = self._create_device("ROUTER", 760, 100, "R5")
        r6 = self._create_device("ROUTER", 760, 340, "R6")
        r7 = self._create_device("ROUTER", 910, 145, "R7")
        r8 = self._create_device("ROUTER", 950, 300, "R8")

        # LAN 1 (192.168.1.0/24 - R1 arkası): Switch + Hub + DHCP + DNS + İstemciler
        sw0 = self._create_device("SWITCH", 170, 220, "SW0")
        dhcp0 = self._create_device("DHCP_SERVER", 55, 105, "DHCP0")
        dns0 = self._create_device("DNS_SERVER", 55, 220, "DNS0")
        pc0 = self._create_device("CLIENT", 170, 95, "PC0")
        hub0 = self._create_device("HUB", 170, 345, "Hub0")
        pc_hub = self._create_device("CLIENT", 55, 345, "PC_Hub")

        # LAN 2 (10.20.0.0/24 - R7 arkası): Switch + Wireless AP + WiFi İstemci
        sw1 = self._create_device("SWITCH", 1070, 120, "SW1")
        ap0 = self._create_device("REMOTE_ACCESS_POINT", 1190, 70, "AP0")
        pc_wifi = self._create_device("CLIENT", 1300, 70, "PC_WiFi")

        # LAN 3 (10.30.0.0/24 - R8 arkası): Switch + İstemciler
        sw2 = self._create_device("SWITCH", 1100, 305, "SW2")
        pc2 = self._create_device("CLIENT", 1225, 255, "PC2")
        pc3 = self._create_device("CLIENT", 1225, 360, "PC3")

        # LAN 1 Bağlantıları
        self._connect_devices("R1", "SW0", "CAT6", 15, auto_dhcp=False)
        self._connect_devices("DHCP0", "SW0", "CAT6", 10, auto_dhcp=False)
        self._connect_devices("DNS0", "SW0", "CAT6", 10, auto_dhcp=False)
        self._connect_devices("PC0", "SW0", "CAT6", 15, auto_dhcp=False)
        self._connect_devices("Hub0", "SW0", "CAT5E", 20, auto_dhcp=False)
        self._connect_devices("PC_Hub", "Hub0", "CAT5E", 10, auto_dhcp=False)

        # 8-Router Omurga Bağlantıları (14 kenar: hızlı uzun fiber vs yavaş kısa bakır/seri)
        self._connect_devices("R1", "R2", "FIBER_OM4", 35, auto_dhcp=False)
        self._connect_devices("R1", "R3", "CAT5", 85, auto_dhcp=False)
        self._connect_devices("R1", "R4", "CAT5E", 75, auto_dhcp=False)
        self._connect_devices("R1", "R8", "SERIAL_V35", 1200, auto_dhcp=False)  # Tek hop ama çok pahalı
        self._connect_devices("R2", "R4", "FIBER_OS2_ER", 120, auto_dhcp=False)
        self._connect_devices("R2", "R5", "CAT6", 60, auto_dhcp=False)
        self._connect_devices("R2", "R3", "CAT6A", 30, auto_dhcp=False)
        self._connect_devices("R3", "R4", "CAT5E", 65, auto_dhcp=False)
        self._connect_devices("R3", "R6", "CAT5", 90, auto_dhcp=False)
        self._connect_devices("R4", "R5", "AOC_OPTIC", 45, auto_dhcp=False)
        self._connect_devices("R4", "R6", "CAT6", 55, auto_dhcp=False)
        self._connect_devices("R5", "R7", "FIBER_OS2_ER", 90, auto_dhcp=False)
        self._connect_devices("R5", "R6", "CAT6A", 35, auto_dhcp=False)
        self._connect_devices("R6", "R8", "CAT5E", 95, auto_dhcp=False)
        self._connect_devices("R7", "R8", "FIBER_OM4", 30, auto_dhcp=False)

        # LAN 2 & LAN 3 Bağlantıları
        self._connect_devices("R7", "SW1", "CAT6", 15, auto_dhcp=False)
        self._connect_devices("AP0", "SW1", "CAT6", 20, auto_dhcp=False)
        self._connect_devices("PC_WiFi", "AP0", "CAT6", 10, auto_dhcp=False)

        self._connect_devices("R8", "SW2", "CAT6", 15, auto_dhcp=False)
        self._connect_devices("PC2", "SW2", "CAT6", 15, auto_dhcp=False)
        self._connect_devices("PC3", "SW2", "CAT6", 15, auto_dhcp=False)

        # Arayüz & DHCP/DNS Yapılandırması
        r1_lan = next(i.name for i in r1.get_all_interfaces() if i.peer and i.peer.device is sw0)
        r7_lan = next(i.name for i in r7.get_all_interfaces() if i.peer and i.peer.device is sw1)
        r8_lan = next(i.name for i in r8.get_all_interfaces() if i.peer and i.peer.device is sw2)

        r1.configure_interface(r1_lan, "192.168.1.1", "255.255.255.0")
        r7.configure_interface(r7_lan, "10.20.0.1", "255.255.255.0")
        r7.enable_dhcp(r7_lan, "10.20.0.10", "10.20.0.50", dns_server_ip="192.168.1.3")
        r8.configure_interface(r8_lan, "10.30.0.1", "255.255.255.0")
        r8.enable_dhcp(r8_lan, "10.30.0.10", "10.30.0.50", dns_server_ip="192.168.1.3")

        dhcp0.get_interface("eth0").configure_network("192.168.1.2", "255.255.255.0", "192.168.1.1", False, "192.168.1.2", "192.168.1.3")
        dhcp0.dhcp_service.start_ip = ipaddress.IPv4Address("192.168.1.10")
        dhcp0.dhcp_service.end_ip = ipaddress.IPv4Address("192.168.1.50")
        dhcp0.dhcp_service.gateway_ip = "192.168.1.1"
        dhcp0.dhcp_service.dns_server_ip = "192.168.1.3"
        dhcp0.dhcp_service.server_ip = "192.168.1.2"

        dns0.get_interface("eth0").configure_network("192.168.1.3", "255.255.255.0", "192.168.1.1", False, None, "192.168.1.3")
        dns0.add_record("pc0.local", "192.168.1.10")
        dns0.add_record("pchub.local", "192.168.1.11")
        dns0.add_record("wifi.local", "10.20.0.10")
        dns0.add_record("pc2.local", "10.30.0.10")
        dns0.add_record("pc3.local", "10.30.0.11")

        self.simulator.on_start = self._trigger_all_dhcp

        self.src_router_var.set("R1")
        self.dst_router_var.set("R8")
        self.tx_src_var.set("PC0")
        self.tx_dst_var.set("pc2.local")
        self.selected_device_name = "R1"

        self.recalculate_routes_and_compare()
        self._refresh_device_selectors()
        self._refresh_properties_view()
        self.root.after(80, self.fit_to_screen)
        self._log_info("8 router + 3 yerel ağdan oluşan örnek topoloji yüklendi. Başlatmak için '▶ Başlat' veya tekil DORA kullanın.")

    # ------------------------------------------------------------------ #
    # Tekil / Toplu DORA ve Simülasyon Motoru (60 FPS Animasyon)
    # ------------------------------------------------------------------ #
    def _trigger_all_dhcp(self):
        for dev in self.devices:
            if dev.device_type == "CLIENT":
                for iface in dev.get_all_interfaces():
                    if iface.oper_up and iface.peer is not None and iface.is_dhcp_enabled and iface.ip_address is None:
                        dev.dhcp_discover(iface)

    def _trigger_all_dhcp_and_run(self):
        events = self.simulator.run_action(self._trigger_all_dhcp)
        self._append_tick_logs()
        self._spawn_animations(events)
        self._update_status_badges()
        if not self.is_running:
            self.toggle_play()

    def start_device_dora(self, dev, interface=None, auto_play: bool = True, reset_existing_ip: bool = True) -> bool:
        """Yalnızca seçili tek bir cihaz için DHCP DORA sürecini başlatır."""
        if dev is None:
            return False
        target_iface = interface
        if target_iface is None:
            for iface in dev.get_all_interfaces():
                if iface.oper_up and iface.peer is not None:
                    target_iface = iface
                    break
        if target_iface is None or not target_iface.oper_up or target_iface.peer is None:
            messagebox.showwarning("Uyarı", f"{dev.name} cihazında bağlı ve aktif bir arayüz bulunamadı.")
            return False

        target_iface.is_dhcp_enabled = True
        if reset_existing_ip:
            target_iface.ip_address = None
            target_iface.subnet_mask = None
            target_iface.gateway_address = None
            target_iface.dhcp_server_address = None
            target_iface.dns_server_address = None

        events = self.simulator.run_action(lambda: dev.dhcp_discover(target_iface))
        self._append_tick_logs()
        self._log_info(f"{dev.name} ({target_iface.name}) için tekil DHCP DORA (DISCOVER) başlatıldı.")
        self._spawn_animations(events)
        self._update_status_badges()
        self._refresh_properties_view()
        self._draw_workspace()
        self.status_var.set(f"{dev.name} ({target_iface.name}) için DORA işlemi başlatıldı.")

        if auto_play and not self.is_running:
            self.toggle_play()
        return True

    def reset_simulation(self):
        self._stop_loop()
        self._cancel_anim()
        self._load_sample_topology()

    def toggle_play(self):
        if self.is_running:
            self._stop_loop()
        else:
            self.is_running = True
            self.btn_play.configure(text="⏸ Duraklat")
            if self._anim_after_id is None:
                self._schedule_next_tick(immediate=True)

    def _stop_loop(self):
        self.is_running = False
        self.btn_play.configure(text="▶ Başlat")
        if self._loop_after_id is not None:
            self.root.after_cancel(self._loop_after_id)
            self._loop_after_id = None

    def _schedule_next_tick(self, immediate: bool = False):
        if not self.is_running:
            return
        if self._loop_after_id is not None:
            self.root.after_cancel(self._loop_after_id)
            self._loop_after_id = None
        if not self.simulator.has_pending_frames():
            self._stop_loop()
            self.status_var.set("Simülasyon tamamlandı (kuyruk boş).")
            return
        delay = 30 if immediate else 90
        self._loop_after_id = self.root.after(delay, self._run_scheduled_tick)

    def _run_scheduled_tick(self):
        self._loop_after_id = None
        if not self.is_running:
            return
        events = self.step_once()
        if not events:
            # Bu tick'te hareketli kare yoksa bir sonraki tick'i hızla kontrol et
            self._schedule_next_tick(immediate=False)

    def step_once(self) -> List[FrameEvent]:
        events = self.simulator.step()
        self._append_tick_logs()
        self._update_status_badges()
        self._refresh_properties_view()
        if events:
            self._spawn_animations(events)
        else:
            self._draw_workspace()
            if not self.simulator.has_pending_frames():
                self.status_var.set("İşlenecek bekleyen çerçeve yok.")
        return events

    def _cancel_anim(self):
        if self._anim_after_id is not None:
            self.root.after_cancel(self._anim_after_id)
            self._anim_after_id = None
        self._active_animations.clear()
        self.canvas.delete("packet_anim")

    def _spawn_animations(self, events: List[FrameEvent]):
        self._cancel_anim()
        if not events:
            return
        for ev in events:
            n1, n2 = ev.src_device.name, ev.dst_device.name
            if n1 not in self.positions or n2 not in self.positions:
                continue
            color, tag = _frame_color_and_tag(ev.frame)
            self._active_animations.append(
                {
                    "src": n1,
                    "dst": n2,
                    "color": color,
                    "tag": tag,
                    "progress": 0.0,
                }
            )
        if self._active_animations:
            self._anim_start_time = time.perf_counter()
            self._anim_duration_s = max(0.20, (int(self.speed_var.get()) * 0.78) / 1000.0)
            self._animate_packets()

    def _animate_packets(self):
        if not self._active_animations:
            self._anim_after_id = None
            self.canvas.delete("packet_anim")
            return

        elapsed = time.perf_counter() - self._anim_start_time
        raw_t = min(1.0, elapsed / self._anim_duration_s)
        # Cubic smoothstep easing: hızlanıp hedefe yumuşak iniş
        eased_t = raw_t * raw_t * (3.0 - 2.0 * raw_t)

        for anim in self._active_animations:
            anim["progress"] = eased_t
            anim["raw_t"] = raw_t

        self._draw_packet_animations()

        if raw_t < 1.0:
            self._anim_after_id = self.root.after(16, self._animate_packets)
        else:
            self._anim_after_id = None
            self._active_animations.clear()
            self.canvas.delete("packet_anim")
            if self.is_running:
                self._schedule_next_tick(immediate=False)

    def _update_status_badges(self):
        pending = sum(
            iface.inbox.qsize()
            for dev in self.simulator.devices
            for iface in dev.get_all_interfaces()
        )
        t = self.simulator.last_tick if self.simulator.last_tick is not None else 0
        self.tick_badge_var.set(f"Tick: {t} | Kuyruk: {pending}")

    # ------------------------------------------------------------------ #
    # Log Çıktı Penceresi
    # ------------------------------------------------------------------ #
    def _log_info(self, message: str):
        self._insert_log_line(f"[INFO] {message}", "INFO")

    def _clear_log(self):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _classify_log_tag(self, entry) -> str:
        if isinstance(entry, FrameEvent):
            _, tag = _frame_color_and_tag(entry.frame)
            if "ARP" in tag:
                return "ARP"
            if "DHCP" in tag:
                return "DHCP"
            if "DNS" in tag:
                return "DNS"
            if tag in ("MCAST", "IGMP"):
                return "MULTICAST"
            if tag == "BCAST":
                return "BROADCAST"
            return "UNICAST"
        if isinstance(entry, PacketEvent):
            return entry.event_type if entry.event_type in SIM_LOG_COLORS else "INFO"
        return "INFO"

    def _should_show_entry(self, entry) -> bool:
        flt = self.log_filter_var.get()
        if flt == "FRAMES":
            return isinstance(entry, FrameEvent)
        if flt == "EVENTS":
            return isinstance(entry, PacketEvent)
        if flt == "DROPPED":
            return isinstance(entry, PacketEvent) and entry.event_type == "DROPPED"
        return True

    def _insert_log_line(self, text: str, tag: str):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, text + "\n", tag)
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _append_tick_logs(self):
        for entry in self.simulator.get_last_tick_logs():
            if self._should_show_entry(entry):
                self._insert_log_line(entry.summary(), self._classify_log_tag(entry))

    def _rerender_logs(self):
        self._clear_log()
        for entry in self.simulator.all_logs:
            if self._should_show_entry(entry):
                self._insert_log_line(entry.summary(), self._classify_log_tag(entry))

    # ------------------------------------------------------------------ #
    # Trafik Gönderimi & Algoritma Karşılaştırması
    # ------------------------------------------------------------------ #
    def _on_tx_type_change(self, _event=None):
        if self.tx_type_var.get() == "MULTICAST":
            cur = self.tx_dst_var.get().strip()
            if not cur or not is_multicast_ip(cur):
                self.tx_dst_var.set("239.1.1.1")

    def _send_custom_traffic(self, auto_play: bool = True):
        src_name = self.tx_src_var.get()
        src_dev = self.device_map.get(src_name)
        if src_dev is None:
            messagebox.showwarning("Uyarı", "Lütfen geçerli bir kaynak cihaz seçin.")
            return

        tx_type = self.tx_type_var.get()
        dst = self.tx_dst_var.get().strip()
        payload = self.tx_payload_var.get() or "Test"

        if tx_type == "DHCP_DISCOVER":
            if src_dev.device_type != "CLIENT":
                messagebox.showwarning("Uyarı", "DHCP DORA yalnızca Client (PC) cihazlarında başlatılabilir.")
                return
            self.start_device_dora(src_dev, auto_play=auto_play)
            return

        def action():
            if tx_type == "UNICAST":
                if not dst:
                    raise ValueError("Unicast için hedef IP veya domain girin.")
                src_dev.send_unicast(dst, payload)
            elif tx_type == "MULTICAST":
                src_dev.send_multicast(dst or "239.1.1.1", payload)
            elif tx_type == "BROADCAST":
                src_dev.send_broadcast(payload)
            elif tx_type == "ARP_REQUEST":
                if not dst:
                    raise ValueError("ARP Request için hedef IP girin.")
                src_dev.resolve_arp(dst)
            elif tx_type == "DNS_QUERY":
                if not dst:
                    raise ValueError("DNS sorgusu için domain adı girin.")
                src_dev.resolve_dns(dst)

        try:
            events = self.simulator.run_action(action)
        except Exception as exc:
            messagebox.showerror("Gönderim Hatası", str(exc))
            return

        self._append_tick_logs()
        self._spawn_animations(events)
        self._update_status_badges()
        self.status_var.set(f"{src_name} üzerinden {tx_type} trafiği başlatıldı.")
        if auto_play and not self.is_running:
            self.toggle_play()

    def recalculate_routes_and_compare(self):
        routers = [d for d in self.devices if d.device_type == "ROUTER"]
        if not routers:
            self.highlighted_path = []
            self._draw_workspace()
            return

        algo = self.active_algorithm.get()
        table_ms = update_all_routing_tables(routers, algorithm=algo)

        src = self.src_router_var.get()
        dst = self.dst_router_var.get()
        if src not in self.device_map or dst not in self.device_map:
            self.highlighted_path = []
            self._refresh_properties_view()
            self._draw_workspace()
            return

        results = compare_algorithms(routers, src, dst)
        chosen = results.get(algo, results["DIJKSTRA"])
        self.highlighted_path = chosen["path"]

        if self.highlighted_path:
            hops = max(len(self.highlighted_path) - 1, 0)
            self.algo_banner.configure(
                text=f"En Kısa Yol ({algo}): {' ➜ '.join(self.highlighted_path)}\nMaliyet: {chosen['cost']} | {hops} Hop",
                bg="#ebf5ef",
                fg="#2c5e47",
            )
        else:
            self.algo_banner.configure(
                text=f"{src} ile {dst} arasında açık yol bulunamadı.",
                bg="#faeded",
                fg="#8f3636",
            )

        for item in self.comp_tree.get_children():
            self.comp_tree.delete(item)
        for name in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"):
            info = results[name]
            p_str = "→".join(info["path"]) if info["path"] else "Ulaşılamaz"
            c_str = f"{info['cost']}" if info["cost"] != float("inf") else "∞"
            h_str = str(max(len(info["path"]) - 1, 0)) if info["path"] else "-"
            self.comp_tree.insert(
                "",
                tk.END,
                values=(
                    name,
                    p_str,
                    c_str,
                    h_str,
                    f"{info['time_ms']:.4f}",
                    f"{info['all_pairs_ms']:.4f}",
                    info["complexity"],
                    info["est_ops"],
                ),
            )

        self._last_algo_results = results
        self._draw_bar_chart(results)
        self._write_algo_notes(src, dst, results, algo, table_ms)
        self._refresh_properties_view()
        self._draw_workspace()

    def _redraw_cached_bar_chart(self):
        if self._last_algo_results is not None:
            self._draw_bar_chart(self._last_algo_results)

    def _draw_bar_chart(self, results: dict):
        self.chart_canvas.delete("all")
        w = max(self.chart_canvas.winfo_width(), 320)
        max_t = max(
            max(results[k]["time_ms"], results[k]["all_pairs_ms"], 0.0001)
            for k in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL")
        )
        colors = {"DIJKSTRA": "#4ea37a", "BELLMAN_FORD": "#d69c49", "FLOYD_WARSHALL": "#8776c2"}

        # Mini lejant: Dolu bar = Tek Çift, Açık/Çizgili bar = Tüm Ağ
        self.chart_canvas.create_rectangle(10, 6, 22, 14, fill="#4ea37a", outline="")
        self.chart_canvas.create_text(26, 10, text="Tek Çift (ms)", anchor="w", fill="#475569", font=("Segoe UI", 7, "bold"))
        self.chart_canvas.create_rectangle(116, 6, 128, 14, fill="#cfe6db", outline="#4ea37a")
        self.chart_canvas.create_text(132, 10, text="Tüm Ağ / Tüm Çiftler (ms)", anchor="w", fill="#475569", font=("Segoe UI", 7, "bold"))

        y = 24
        label_x = 10
        bar_x = 114
        usable_w = max(40, w - bar_x - 86)
        for key in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"):
            col = colors[key]
            t_single = results[key]["time_ms"]
            t_all = results[key]["all_pairs_ms"]
            bw1 = max(int(usable_w * (max(t_single, 0.0001) / max_t)), 5)
            bw2 = max(int(usable_w * (max(t_all, 0.0001) / max_t)), 5)

            self.chart_canvas.create_text(label_x, y + 14, text=key, anchor="w", fill="#334155", font=("Consolas", 8, "bold"))
            self.chart_canvas.create_rectangle(bar_x, y, bar_x + bw1, y + 12, fill=col, outline="")
            self.chart_canvas.create_text(bar_x + bw1 + 5, y + 6, text=f"{t_single:.4f} ms", anchor="w", fill="#334155", font=("Consolas", 7))

            self.chart_canvas.create_rectangle(bar_x, y + 15, bar_x + bw2, y + 27, fill="#e6ebf2", outline=col, width=1.2)
            self.chart_canvas.create_text(bar_x + bw2 + 5, y + 21, text=f"{t_all:.4f} ms", anchor="w", fill="#64748b", font=("Consolas", 7))
            y += 42

    def _write_algo_notes(self, src, dst, results, active_algo, table_ms):
        self.algo_notes.delete("1.0", tk.END)
        fastest_single = min(results.keys(), key=lambda k: results[k]["time_ms"])
        fastest_all = min(results.keys(), key=lambda k: results[k]["all_pairs_ms"])
        slowest_single = max(results[k]["time_ms"] for k in results) or 1e-6

        sample = results[active_algo]
        v_cnt = sample["vertex_count"]
        e_cnt = sample["edge_count"]
        breakdown = sample.get("breakdown", [])

        lines = [
            f"Graf: {v_cnt} Router (V) | {e_cnt} Yönlü Bağlantı (E) | Çift: {src} -> {dst}",
            f"• Tek Çift En Hızlı : {fastest_single} ({results[fastest_single]['time_ms']:.4f} ms)",
            f"• Tüm Ağ En Hızlı   : {fastest_all} ({results[fastest_all]['all_pairs_ms']:.4f} ms)",
            f"• Aktif Tablo ({active_algo}): {table_ms:.4f} ms",
            "",
            f"Seçili Yol Adımları ({active_algo}):",
        ]
        if breakdown:
            for u, v, ctype, lcost, cum in breakdown:
                lines.append(f"  {u} ──[{ctype}: {lcost}]──> {v}  (Toplam: {cum})")
        else:
            lines.append("  Ulaşılabilir yol yok.")

        lines.extend([
            "",
            "Algoritma Karşılaştırması:",
            f"  Dijkstra       {results['DIJKSTRA']['complexity']} ({results['DIJKSTRA']['est_ops']} op) | Tek: {results['DIJKSTRA']['time_ms']:.4f}ms | Oran: {slowest_single / max(results['DIJKSTRA']['time_ms'], 1e-6):.2f}x",
            f"  Bellman-Ford   {results['BELLMAN_FORD']['complexity']} ({results['BELLMAN_FORD']['est_ops']} op) | Tek: {results['BELLMAN_FORD']['time_ms']:.4f}ms | Oran: {slowest_single / max(results['BELLMAN_FORD']['time_ms'], 1e-6):.2f}x",
            f"  Floyd-Warshall {results['FLOYD_WARSHALL']['complexity']} ({results['FLOYD_WARSHALL']['est_ops']} op) | Tek: {results['FLOYD_WARSHALL']['time_ms']:.4f}ms | TümAğ: {results['FLOYD_WARSHALL']['all_pairs_ms']:.4f}ms",
        ])
        self.algo_notes.insert(tk.END, "\n".join(lines))

    def _refresh_device_selectors(self):
        routers = [d.name for d in self.devices if d.device_type == "ROUTER"]
        self.src_router_combo["values"] = routers
        self.dst_router_combo["values"] = routers
        if routers and self.src_router_var.get() not in routers:
            self.src_router_var.set(routers[0])
        if routers and self.dst_router_var.get() not in routers:
            self.dst_router_var.set(routers[-1])

        endpoints = [d.name for d in self.devices if d.device_type in ("CLIENT", "ROUTER", "DNS_SERVER")]
        self.tx_src_combo["values"] = endpoints
        if endpoints and self.tx_src_var.get() not in endpoints:
            self.tx_src_var.set(endpoints[0])

        ips = ["239.1.1.1"]
        for d in self.devices:
            for iface in d.get_all_interfaces():
                if iface.ip_address:
                    ips.append(iface.ip_address)
            if d.device_type == "DNS_SERVER":
                ips.extend(d.dns_service.records.keys())
            elif d.device_type == "ROUTER" and d.dns_service is not None:
                ips.extend(d.dns_service.records.keys())
        self.tx_dst_combo["values"] = sorted(set(ips))

    # ------------------------------------------------------------------ #
    # Cihaz Özellik Penceresi (Tam Etkileşimli)
    # ------------------------------------------------------------------ #
    def _populate_device_inspector(self, container, dev):
        for w in container.winfo_children():
            w.destroy()

        if dev is None:
            ttk.Label(container, text="Özelliklerini görmek için haritadan bir cihaza tıklayın.").pack(anchor="w", pady=10)
            return

        # 1. Genel Durum Kartı
        gen = ttk.LabelFrame(container, text=" Cihaz Durumu ", padding=6)
        gen.pack(fill=tk.X, pady=(0, 6))
        top_row = ttk.Frame(gen)
        top_row.pack(fill=tk.X)
        ttk.Label(top_row, text=f"{dev.name}  ({dev.device_type})", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        status_pill = tk.Label(
            top_row,
            text="AÇIK" if dev.active else "KAPALI",
            bg="#dcfce7" if dev.active else "#fee2e2",
            fg="#166534" if dev.active else "#991b1b",
            font=("Segoe UI", 7, "bold"),
            padx=6,
            pady=1,
        )
        status_pill.pack(side=tk.RIGHT)

        btn_row = ttk.Frame(gen)
        btn_row.pack(fill=tk.X, pady=(6, 0))
        power_txt = "Cihazı Kapat" if dev.active else "Cihazı Aç"
        ttk.Button(btn_row, text=power_txt, command=lambda: self._toggle_device_power(dev)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btn_row, text="Cihazı Sil", style="Danger.TButton", command=lambda: self._delete_device_and_redraw(dev.name)).pack(side=tk.RIGHT)

        # 2. Tekil Client için DORA & Hızlı Kontroller
        if dev.device_type == "CLIENT":
            dora_box = ttk.LabelFrame(container, text=" Tekil DHCP (DORA) İşlemi ", padding=6)
            dora_box.pack(fill=tk.X, pady=(0, 6))
            connected_ifaces = [i for i in dev.get_all_interfaces() if i.peer is not None]
            if not connected_ifaces:
                ttk.Label(dora_box, text="DORA için önce cihazı bir ağa bağlayın.", style="Muted.TLabel").pack(anchor="w")
            else:
                iface_names = [i.name for i in connected_ifaces]
                sel_if_var = tk.StringVar(value=iface_names[0])
                if len(iface_names) > 1:
                    row = ttk.Frame(dora_box)
                    row.pack(fill=tk.X, pady=(0, 4))
                    ttk.Label(row, text="Arayüz:").pack(side=tk.LEFT)
                    ttk.Combobox(row, textvariable=sel_if_var, values=iface_names, state="readonly", width=10).pack(side=tk.LEFT, padx=6)

                d_btns = ttk.Frame(dora_box)
                d_btns.pack(fill=tk.X)
                ttk.Button(
                    d_btns,
                    text="⚡ Bu Cihaz İçin DORA Başlat",
                    style="Success.TButton",
                    command=lambda: self.start_device_dora(dev, dev.get_interface(sel_if_var.get()), auto_play=True),
                ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # 3. Ağ Arayüzleri
        if_box = ttk.LabelFrame(container, text=" Ağ Arayüzleri ", padding=6)
        if_box.pack(fill=tk.X, pady=(0, 6))
        for iface in dev.get_all_interfaces():
            if not iface.peer and not iface.ip_address and dev.device_type in ("SWITCH", "HUB", "REMOTE_ACCESS_POINT"):
                continue
            row = ttk.Frame(if_box)
            row.pack(fill=tk.X, pady=3)
            state_lbl = "UP" if iface.oper_up else "DOWN"
            peer_txt = f"→ {iface.peer.device.name}:{iface.peer.name}" if iface.peer and iface.peer.device else "(Boş)"
            info = f"{iface.name} [{state_lbl}] {peer_txt} | MAC: {mac.bytes_to_mac(iface.mac_address)}\nIP: {iface.ip_address or '-'} / {iface.subnet_mask or '-'} | GW: {iface.gateway_address or '-'} | DNS: {iface.dns_server_address or '-'}"
            ttk.Label(row, text=info, font=("Consolas", 8), wraplength=355).pack(anchor="w")

            if dev.device_type in ("CLIENT", "ROUTER", "DHCP_SERVER", "DNS_SERVER"):
                act = ttk.Frame(row)
                act.pack(fill=tk.X, pady=(2, 0))
                ttk.Button(act, text="IP / Ağ Ayarla", command=lambda d=dev, i=iface: self._prompt_configure_interface(d, i)).pack(side=tk.LEFT, padx=(0, 4))
                ttk.Button(act, text="Port Kapat" if iface.admin_up else "Port Aç", command=lambda i=iface: self._toggle_iface(i)).pack(side=tk.LEFT, padx=(0, 4))
                if dev.device_type == "CLIENT" and iface.peer is not None:
                    ttk.Button(act, text="DORA", command=lambda d=dev, i=iface: self.start_device_dora(d, i, auto_play=True)).pack(side=tk.LEFT)

        # 4. Router: Etkileşimli DHCP Görevi + DNS Görevi + Routing Table
        if dev.device_type == "ROUTER":
            self._build_router_dhcp_section(container, dev)
            self._build_router_dns_section(container, dev)
            self._build_router_routing_section(container, dev)

        # 5. Switch / AP: MAC & IGMP Tabloları + SSID
        if dev.device_type in ("SWITCH", "REMOTE_ACCESS_POINT"):
            mac_box = ttk.LabelFrame(container, text=" MAC Tablosu & IGMP ", padding=6)
            mac_box.pack(fill=tk.X, pady=(0, 6))
            if dev.device_type == "REMOTE_ACCESS_POINT":
                ssid_row = ttk.Frame(mac_box)
                ssid_row.pack(fill=tk.X, pady=(0, 4))
                ttk.Label(ssid_row, text="SSID:").pack(side=tk.LEFT)
                ssid_var = tk.StringVar(value=dev.ssid)
                ttk.Entry(ssid_row, textvariable=ssid_var, width=16).pack(side=tk.LEFT, padx=4)
                ttk.Button(ssid_row, text="Uygula", command=lambda d=dev, v=ssid_var: self._set_ap_ssid(d, v.get())).pack(side=tk.LEFT)

            lines = [f"{mac.bytes_to_mac(m)} → {p.name}" for m, p in dev.mac_table.items()]
            if dev.multicast_table:
                for mmac, ports in dev.multicast_table.items():
                    lines.append(f"IGMP {mac.bytes_to_mac(mmac)} → {[p.name for p in ports]}")
            ttk.Label(mac_box, text="\n".join(lines) if lines else "(MAC tablosu boş)", font=("Consolas", 8)).pack(anchor="w")
            ttk.Button(mac_box, text="MAC Tablosunu Temizle", command=lambda d=dev: self._clear_switch_mac(d)).pack(anchor="w", pady=(4, 0))

        # 6. DHCP Sunucu: Havuz Düzenleme & Kira Tablosu
        if dev.device_type == "DHCP_SERVER":
            d_box = ttk.LabelFrame(container, text=" DHCP Sunucu Ayarları & Kiralar ", padding=6)
            d_box.pack(fill=tk.X, pady=(0, 6))
            svc = dev.dhcp_service
            s_var = tk.StringVar(value=str(svc.start_ip))
            e_var = tk.StringVar(value=str(svc.end_ip))
            gw_var = tk.StringVar(value=svc.gateway_ip or "")
            dns_var = tk.StringVar(value=svc.dns_server_ip or "")

            grid = ttk.Frame(d_box)
            grid.pack(fill=tk.X)
            for idx, (lbl, var) in enumerate((("Başlangıç:", s_var), ("Bitiş:", e_var), ("Gateway:", gw_var), ("DNS:", dns_var))):
                ttk.Label(grid, text=lbl).grid(row=idx // 2, column=(idx % 2) * 2, sticky="w", padx=2, pady=2)
                ttk.Entry(grid, textvariable=var, width=14).grid(row=idx // 2, column=(idx % 2) * 2 + 1, sticky="ew", padx=2, pady=2)

            def apply_pool():
                try:
                    svc.start_ip = ipaddress.IPv4Address(s_var.get().strip())
                    svc.end_ip = ipaddress.IPv4Address(e_var.get().strip())
                    svc.gateway_ip = gw_var.get().strip() or None
                    svc.dns_server_ip = dns_var.get().strip() or None
                    self._log_info(f"{dev.name}: DHCP havuzu güncellendi ({s_var.get()} - {e_var.get()}).")
                    self._refresh_properties_view()
                except ValueError as exc:
                    messagebox.showerror("Hatalı IP", str(exc))

            b_row = ttk.Frame(d_box)
            b_row.pack(fill=tk.X, pady=(4, 4))
            ttk.Button(b_row, text="Havuzu Kaydet", style="Primary.TButton", command=apply_pool).pack(side=tk.LEFT, padx=(0, 4))
            ttk.Button(b_row, text="Kiraları Temizle", command=lambda s=svc: (s.leases.clear(), s.offered.clear(), self._refresh_properties_view())).pack(side=tk.LEFT)

            leases = [f"{mac.bytes_to_mac(m)} → {ip}" for m, ip in svc.leases.items()]
            ttk.Label(d_box, text="\n".join(leases) if leases else "(Henüz kiralanan IP yok)", font=("Consolas", 8)).pack(anchor="w")

        # 7. DNS Sunucu: Etkileşimli Kayıt Ekle/Sil
        if dev.device_type == "DNS_SERVER":
            self._build_dns_records_widget(container, " DNS Sunucu Kayıtları ", dev.dns_service, dev.name)

        # 8. ARP, DNS Cache, IGMP & Alınan Paketler
        if dev.device_type in ("CLIENT", "ROUTER", "DHCP_SERVER", "DNS_SERVER"):
            arp_box = ttk.LabelFrame(container, text=" ARP, DNS Önbelleği & Paketler ", padding=6)
            arp_box.pack(fill=tk.X, pady=(0, 6))
            arp_lines = [f"{ip} → {mac.bytes_to_mac(m)}" for ip, m in zip(dev.arp_table["IPv4"], dev.arp_table["MAC"])]
            if dev.dns_cache:
                arp_lines.append("DNS Cache: " + ", ".join(f"{k}={v}" for k, v in dev.dns_cache.items()))
            if dev.received_packets:
                arp_lines.append(f"Alınan Paket ({len(dev.received_packets)}): son='{getattr(dev.received_packets[-1], 'payload', dev.received_packets[-1])}'")
            ttk.Label(arp_box, text="\n".join(arp_lines) if arp_lines else "(Boş)", font=("Consolas", 8), wraplength=355).pack(anchor="w")

            if dev.device_type == "CLIENT":
                igmp_row = ttk.Frame(arp_box)
                igmp_row.pack(fill=tk.X, pady=(5, 0))
                mcast_var = tk.StringVar(value="239.1.1.1")
                ttk.Entry(igmp_row, textvariable=mcast_var, width=13).pack(side=tk.LEFT, padx=(0, 4))
                ttk.Button(igmp_row, text="IGMP Join", command=lambda d=dev, v=mcast_var: self._toggle_igmp(d, v.get().strip(), True)).pack(side=tk.LEFT, padx=(0, 3))
                ttk.Button(igmp_row, text="Leave", command=lambda d=dev, v=mcast_var: self._toggle_igmp(d, v.get().strip(), False)).pack(side=tk.LEFT)

    def _build_router_dhcp_section(self, container, dev: Router):
        box = ttk.LabelFrame(container, text=" Router DHCP Görevi (Aç / Kapat) ", padding=6)
        box.pack(fill=tk.X, pady=(0, 6))

        eth_ifaces = [i.name for i in dev.network_interfaces.get("ETHERNET", [])]
        if not eth_ifaces:
            return
        configured_first = next((i.name for i in dev.get_all_interfaces() if i.ip_address), eth_ifaces[0])
        if_var = tk.StringVar(value=configured_first)

        top = ttk.Frame(box)
        top.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(top, text="Arayüz:").pack(side=tk.LEFT)
        if_combo = ttk.Combobox(top, textvariable=if_var, values=eth_ifaces, state="readonly", width=8)
        if_combo.pack(side=tk.LEFT, padx=4)

        status_lbl = tk.Label(top, font=("Segoe UI", 7, "bold"), padx=6, pady=1)
        status_lbl.pack(side=tk.RIGHT)

        s_var = tk.StringVar()
        e_var = tk.StringVar()
        dns_var = tk.StringVar()

        grid = ttk.Frame(box)
        grid.pack(fill=tk.X)
        ttk.Label(grid, text="Başlangıç IP:").grid(row=0, column=0, sticky="w", padx=2, pady=2)
        ttk.Entry(grid, textvariable=s_var, width=14).grid(row=0, column=1, sticky="ew", padx=2, pady=2)
        ttk.Label(grid, text="Bitiş IP:").grid(row=0, column=2, sticky="w", padx=2, pady=2)
        ttk.Entry(grid, textvariable=e_var, width=14).grid(row=0, column=3, sticky="ew", padx=2, pady=2)
        ttk.Label(grid, text="DNS IP:").grid(row=1, column=0, sticky="w", padx=2, pady=2)
        ttk.Entry(grid, textvariable=dns_var, width=14).grid(row=1, column=1, columnspan=3, sticky="ew", padx=2, pady=2)

        leases_lbl = ttk.Label(box, font=("Consolas", 8), wraplength=355)

        def sync_fields(_event=None):
            iname = if_var.get()
            svc = dev.dhcp_services.get(iname)
            iface = dev.get_interface(iname)
            if svc is not None:
                status_lbl.configure(text="DHCP: AÇIK", bg="#dcfce7", fg="#166534")
                s_var.set(str(svc.start_ip))
                e_var.set(str(svc.end_ip))
                dns_var.set(svc.dns_server_ip or "")
                leases = [f"{mac.bytes_to_mac(m)} → {ip}" for m, ip in svc.leases.items()]
                leases_lbl.configure(text="Kiralar: " + (", ".join(leases) if leases else "yok"))
            else:
                status_lbl.configure(text="DHCP: KAPALI", bg="#fee2e2", fg="#991b1b")
                if iface and iface.ip_address:
                    parts = iface.ip_address.split(".")
                    base = ".".join(parts[:3])
                    s_var.set(f"{base}.10")
                    e_var.set(f"{base}.50")
                else:
                    s_var.set("192.168.1.10")
                    e_var.set("192.168.1.50")
                dns_var.set("")
                leases_lbl.configure(text="")

        if_combo.bind("<<ComboboxSelected>>", sync_fields)
        sync_fields()

        def enable_dhcp_action():
            iname = if_var.get()
            iface = dev.get_interface(iname)
            if iface is None or not iface.ip_address:
                messagebox.showwarning("Uyarı", f"Önce {dev.name}:{iname} arayüzüne bir IP adresi atayın.")
                return
            try:
                ipaddress.IPv4Address(s_var.get().strip())
                ipaddress.IPv4Address(e_var.get().strip())
                dns_val = dns_var.get().strip() or None
                if dns_val:
                    ipaddress.IPv4Address(dns_val)
            except ValueError as exc:
                messagebox.showerror("Geçersiz IP", str(exc))
                return
            dev.enable_dhcp(iname, s_var.get().strip(), e_var.get().strip(), dns_server_ip=dns_val)
            self._log_info(f"{dev.name}:{iname} üzerinde DHCP görevi açıldı ({s_var.get().strip()} - {e_var.get().strip()}).")
            self._refresh_properties_view()

        def disable_dhcp_action():
            iname = if_var.get()
            if dev.disable_dhcp(iname):
                self._log_info(f"{dev.name}:{iname} üzerindeki DHCP görevi kapatıldı.")
            self._refresh_properties_view()

        b_row = ttk.Frame(box)
        b_row.pack(fill=tk.X, pady=(4, 2))
        ttk.Button(b_row, text="DHCP Aç / Güncelle", style="Success.TButton", command=enable_dhcp_action).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        ttk.Button(b_row, text="DHCP Kapat", style="Danger.TButton", command=disable_dhcp_action).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        leases_lbl.pack(anchor="w", pady=(2, 0))

    def _build_router_dns_section(self, container, dev: Router):
        box = ttk.LabelFrame(container, text=" Router DNS Görevi (Aç / Kapat) ", padding=6)
        box.pack(fill=tk.X, pady=(0, 6))

        top = ttk.Frame(box)
        top.pack(fill=tk.X, pady=(0, 4))
        is_on = dev.dns_service is not None
        tk.Label(
            top,
            text=f"DNS: AÇIK ({len(dev.dns_service.records)} kayıt)" if is_on else "DNS: KAPALI",
            bg="#dcfce7" if is_on else "#fee2e2",
            fg="#166534" if is_on else "#991b1b",
            font=("Segoe UI", 7, "bold"),
            padx=6,
            pady=1,
        ).pack(side=tk.LEFT)

        def toggle_dns():
            if dev.dns_service is not None:
                dev.disable_dns()
                self._log_info(f"{dev.name}: Router DNS görevi kapatıldı.")
            else:
                dev.enable_dns()
                self._log_info(f"{dev.name}: Router DNS görevi açıldı.")
            self._refresh_device_selectors()
            self._refresh_properties_view()

        ttk.Button(
            top,
            text="DNS Görevini Kapat" if is_on else "DNS Görevini Aç",
            style="Danger.TButton" if is_on else "Success.TButton",
            command=toggle_dns,
        ).pack(side=tk.RIGHT)

        if is_on:
            self._build_dns_records_widget(box, None, dev.dns_service, dev.name)

    def _build_dns_records_widget(self, parent, frame_title: Optional[str], dns_service, dev_name: str):
        host = ttk.LabelFrame(parent, text=frame_title, padding=6) if frame_title else ttk.Frame(parent)
        host.pack(fill=tk.X, pady=(0, 6) if frame_title else (2, 0))

        add_row = ttk.Frame(host)
        add_row.pack(fill=tk.X, pady=(0, 4))
        dom_var = tk.StringVar()
        ip_var = tk.StringVar()
        ttk.Entry(add_row, textvariable=dom_var, width=15).pack(side=tk.LEFT, padx=(0, 3))
        ttk.Entry(add_row, textvariable=ip_var, width=13).pack(side=tk.LEFT, padx=(0, 3))

        listbox = tk.Listbox(host, height=4, font=("Consolas", 8), bg="#ffffff", fg="#0f172a")
        for dom, ip in sorted(dns_service.records.items()):
            listbox.insert(tk.END, f"{dom} -> {ip}")

        def add_rec():
            dom = dom_var.get().strip()
            ip_val = ip_var.get().strip()
            if not dom or not ip_val:
                return
            try:
                ipaddress.IPv4Address(ip_val)
            except ValueError:
                messagebox.showerror("Hatalı IP", f"Geçersiz IPv4 adresi: {ip_val}")
                return
            dns_service.add_record(dom, ip_val)
            self._log_info(f"{dev_name}: DNS kaydı eklendi ({dom} -> {ip_val}).")
            self._refresh_device_selectors()
            self._refresh_properties_view()

        def del_rec():
            sel = listbox.curselection()
            if not sel:
                return
            text = listbox.get(sel[0])
            dom = text.split("->")[0].strip()
            dns_service.remove_record(dom)
            self._log_info(f"{dev_name}: DNS kaydı silindi ({dom}).")
            self._refresh_device_selectors()
            self._refresh_properties_view()

        ttk.Button(add_row, text="+ Ekle", style="Primary.TButton", command=add_rec).pack(side=tk.LEFT, padx=(0, 2))
        ttk.Button(add_row, text="Sil", style="Danger.TButton", command=del_rec).pack(side=tk.LEFT)
        listbox.pack(fill=tk.X)

    def _build_router_routing_section(self, container, dev: Router):
        rt_box = ttk.LabelFrame(container, text=" Routing Table & Statik Rota ", padding=6)
        rt_box.pack(fill=tk.X, pady=(0, 6))

        rt_tree = ttk.Treeview(rt_box, columns=("net", "mask", "if", "nh", "m", "p"), show="headings", height=5)
        for c, t, w in (("net", "Ağ", 82), ("mask", "Maske", 82), ("if", "Port", 44), ("nh", "NextHop", 78), ("m", "M", 34), ("p", "Proto", 64)):
            rt_tree.heading(c, text=t)
            rt_tree.column(c, width=w, anchor="center")
        for e in dev.routing_table:
            rt_tree.insert("", tk.END, values=(e.network, e.subnet_mask, e.interface_name, e.next_hop or "Direct", e.metric, e.protocol))
        rt_tree.pack(fill=tk.X)

        btn_row = ttk.Frame(rt_box)
        btn_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(btn_row, text="+ Statik Rota Ekle", command=lambda d=dev: self._prompt_add_static_route(d)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btn_row, text="Statik Rotaları Temizle", command=lambda d=dev: (d.clear_routes("STATIC"), self._refresh_properties_view())).pack(side=tk.LEFT)

    def _refresh_properties_view(self):
        dev = self.device_map.get(self.selected_device_name) if self.selected_device_name else None
        self.prop_title_var.set(f"{dev.name} ({dev.device_type})" if dev else "Bir cihaz seçin")
        self._populate_device_inspector(self.prop_inner, dev)

        alive_windows = []
        for win, wdev, frame in self._floating_windows:
            try:
                if win.winfo_exists() and wdev.name in self.device_map:
                    self._populate_device_inspector(frame, wdev)
                    alive_windows.append((win, wdev, frame))
            except tk.TclError:
                pass
        self._floating_windows = alive_windows

    def _open_floating_device_window(self):
        dev = self.device_map.get(self.selected_device_name) if self.selected_device_name else None
        if dev is None:
            messagebox.showinfo("Bilgi", "Önce haritadan bir cihaz seçin.")
            return
        win = tk.Toplevel(self.root)
        win.title(f"Cihaz Özellikleri — {dev.name} ({dev.device_type})")
        win.geometry("450x580")
        frame = ttk.Frame(win, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        self._populate_device_inspector(frame, dev)
        self._floating_windows.append((win, dev, frame))

    def _prompt_configure_interface(self, dev, iface):
        ip_str = simpledialog.askstring("IPv4 Adresi", f"{dev.name}:{iface.name} için IPv4:", initialvalue=iface.ip_address or "192.168.1.10", parent=self.root)
        if not ip_str:
            return
        mask_str = simpledialog.askstring("Alt Ağ Maskesi", "Subnet Mask:", initialvalue=iface.subnet_mask or "255.255.255.0", parent=self.root) or "255.255.255.0"
        if dev.device_type == "ROUTER":
            dev.configure_interface(iface.name, ip_str.strip(), mask_str.strip())
            self.recalculate_routes_and_compare()
        else:
            gw_str = simpledialog.askstring("Varsayılan Ağ Geçidi", "Default Gateway (opsiyonel):", initialvalue=iface.gateway_address or "", parent=self.root)
            dns_str = simpledialog.askstring("DNS Sunucusu", "DNS Server (opsiyonel):", initialvalue=iface.dns_server_address or "", parent=self.root)
            iface.configure_network(
                ip_str.strip(),
                mask_str.strip(),
                gw_str.strip() if gw_str else None,
                False,
                None,
                dns_str.strip() if dns_str else None,
            )
        self._refresh_device_selectors()
        self._refresh_properties_view()
        self._draw_workspace()

    def _prompt_add_static_route(self, dev: Router):
        net = simpledialog.askstring("Statik Rota", "Hedef Ağ (örn: 10.50.0.0):", parent=self.root)
        if not net:
            return
        mask = simpledialog.askstring("Statik Rota", "Alt Ağ Maskesi:", initialvalue="255.255.255.0", parent=self.root)
        if not mask:
            return
        ports = [i.name for i in dev.get_all_interfaces()]
        iface_name = simpledialog.askstring("Statik Rota", f"Çıkış Portu ({', '.join(ports)}):", initialvalue=ports[0], parent=self.root)
        if not iface_name or dev.get_interface(iface_name.strip()) is None:
            messagebox.showerror("Hata", "Geçersiz port adı.")
            return
        nh = simpledialog.askstring("Statik Rota", "Next-Hop IP (doğrudan bağlıysa boş bırakın):", parent=self.root)
        dev.add_route(net.strip(), mask.strip(), iface_name.strip(), next_hop=nh.strip() if nh else None, metric=1, protocol="STATIC")
        self._refresh_properties_view()

    def _toggle_iface(self, iface):
        if iface.admin_up:
            iface.disable()
        else:
            iface.enable()
        self.recalculate_routes_and_compare()
        self._refresh_properties_view()
        self._draw_workspace()

    def _set_ap_ssid(self, ap_dev, ssid: str):
        if ssid.strip():
            ap_dev.ssid = ssid.strip()
            self._log_info(f"{ap_dev.name}: SSID '{ap_dev.ssid}' olarak güncellendi.")
            self._refresh_properties_view()

    def _clear_switch_mac(self, sw_dev):
        sw_dev.mac_table.clear()
        self._log_info(f"{sw_dev.name}: MAC tablosu temizlendi.")
        self._refresh_properties_view()

    def _toggle_igmp(self, dev, multicast_ip: str, join: bool):
        def act():
            if join:
                dev.join_multicast_group(multicast_ip)
            else:
                dev.leave_multicast_group(multicast_ip)

        try:
            events = self.simulator.run_action(act)
        except ValueError as exc:
            messagebox.showerror("Multicast Hatası", str(exc))
            return
        self._append_tick_logs()
        self._spawn_animations(events)
        self._update_status_badges()
        self._refresh_properties_view()

    # ------------------------------------------------------------------ #
    # Tuval Çizimi (Pastel Paket Tracer Görünümü + Ölçek Dayanıklılığı)
    # ------------------------------------------------------------------ #
    def _draw_grid(self):
        w = max(self.canvas.winfo_width(), 800)
        h = max(self.canvas.winfo_height(), 600)
        step = max(20.0, 38.0 * self.zoom)
        off_x = self.pan_x % step
        off_y = self.pan_y % step
        x = off_x
        while x < w:
            self.canvas.create_line(x, 0, x, h, fill="#ebeff4", tags="static")
            x += step
        y = off_y
        while y < h:
            self.canvas.create_line(0, y, w, y, fill="#ebeff4", tags="static")
            y += step

    def _draw_legend_card(self):
        items = [
            ("Unicast", "#2563eb"),
            ("ARP", "#d97706"),
            ("DHCP", "#059669"),
            ("DNS", "#7c3aed"),
            ("Multicast/IGMP", "#db2777"),
            ("Broadcast", "#0891b2"),
        ]
        cw = max(self.canvas.winfo_width(), 340)
        max_card_w = max(240, cw - 24)
        x0, y0 = 12, 10

        rows = [[]]
        cur_w = 14
        for label, col in items:
            item_w = len(label) * 6.2 + 28
            if rows[-1] and cur_w + item_w > max_card_w:
                rows.append([])
                cur_w = 14
            rows[-1].append((label, col, item_w))
            cur_w += item_w

        row_h = 22
        card_h = len(rows) * row_h + 6
        card_w = min(max_card_w, max(sum(it[2] for it in r) + 16 for r in rows))
        self.canvas.create_rectangle(x0, y0, x0 + card_w, y0 + card_h, fill="#fbfcfd", outline="#d5dde6", width=1, tags="static")

        for r_idx, row in enumerate(rows):
            cx = x0 + 12
            cy = y0 + 14 + r_idx * row_h
            for label, col, item_w in row:
                self.canvas.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=col, outline="", tags="static")
                self.canvas.create_text(cx + 8, cy, text=label, anchor="w", fill="#475569", font=("Segoe UI", 8, "bold"), tags="static")
                cx += item_w

    def _draw_link_led(self, x1, y1, x2, y2, is_up: bool):
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1:
            return
        dist = min(31 * self.zoom, length * 0.34)
        ux, uy = dx / length, dy / length
        lx, ly = x1 + ux * dist, y1 + uy * dist
        r = max(2.2, 3.5 * self.zoom)
        fill = "#22c55e" if is_up else "#ef4444"
        self.canvas.create_oval(lx - r, ly - r, lx + r, ly + r, fill=fill, outline="#334155", width=max(0.8, 1.0 * self.zoom), tags="static")

    def _draw_dhcp_server_icon(self, sx: float, sy: float, z: float, active: bool):
        """Pastel 3D Sunucu Kasası + Zümrüt/Adaçayı DHCP Rozeti."""
        w, h = 17 * z, 21 * z
        depth = 5 * z
        sw = max(0.8, 1.3 * z)
        body_col = "#366859" if active else "#7d8896"
        bezel_col = "#6eb09b" if active else "#a8b2bd"
        side_col = "#498270" if active else "#64707d"
        outline_col = "#24473d" if active else "#475569"

        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 4 * z, sx + w + depth + 3 * z, sy + h + 4 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_polygon(
            sx - w, sy - h, sx - w + depth, sy - h - depth, sx + w + depth, sy - h - depth, sx + w, sy - h,
            fill=bezel_col, outline=outline_col, width=sw, tags="static",
        )
        self.canvas.create_polygon(
            sx + w, sy - h, sx + w + depth, sy - h - depth, sx + w + depth, sy + h - depth, sx + w, sy + h,
            fill=side_col, outline=outline_col, width=sw, tags="static",
        )
        self.canvas.create_rectangle(sx - w, sy - h, sx + w, sy + h, fill=body_col, outline=outline_col, width=sw, tags="static")

        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 3 * z, sx + w - 3 * z, sy - 3 * z, fill="#4c917b" if active else "#64707d", outline="", tags="static")
        self.canvas.create_text(sx, sy - h / 2 - 1 * z, text="DHCP", fill="#f8fafc", font=("Segoe UI", max(6, int(round(8.5 * z))), "bold"), tags="static")

        if z >= 0.52:
            for idx, ry in enumerate((sy + 3 * z, sy + 9 * z, sy + 15 * z)):
                self.canvas.create_line(sx - w + 4 * z, ry, sx + w - 8 * z, ry, fill="#8cd1bb" if active else "#cbd5e1", width=max(0.9, 1.3 * z), tags="static")
                led_col = "#4ade80" if active and idx != 1 else ("#fbbf24" if active else "#ef4444")
                self.canvas.create_oval(sx + w - 6 * z, ry - 2 * z, sx + w - 2 * z, ry + 2 * z, fill=led_col, outline="", tags="static")

    def _draw_dns_server_icon(self, sx: float, sy: float, z: float, active: bool):
        """Pastel 3D Çivit Sunucu Kasası + Küre (Domain Lookup) Amblemi."""
        w, h = 17 * z, 21 * z
        depth = 5 * z
        sw = max(0.8, 1.3 * z)
        body_col = "#3b4275" if active else "#7d8896"
        bezel_col = "#7e86c4" if active else "#a8b2bd"
        side_col = "#525a96" if active else "#64707d"
        outline_col = "#282d54" if active else "#475569"

        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 4 * z, sx + w + depth + 3 * z, sy + h + 4 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_polygon(
            sx - w, sy - h, sx - w + depth, sy - h - depth, sx + w + depth, sy - h - depth, sx + w, sy - h,
            fill=bezel_col, outline=outline_col, width=sw, tags="static",
        )
        self.canvas.create_polygon(
            sx + w, sy - h, sx + w + depth, sy - h - depth, sx + w + depth, sy + h - depth, sx + w, sy + h,
            fill=side_col, outline=outline_col, width=sw, tags="static",
        )
        self.canvas.create_rectangle(sx - w, sy - h, sx + w, sy + h, fill=body_col, outline=outline_col, width=sw, tags="static")

        gr = 7.2 * z
        gy = sy - 7 * z
        self.canvas.create_oval(sx - gr, gy - gr, sx + gr, gy + gr, fill="#616aad" if active else "#64707d", outline="#d4d9f7", width=max(0.8, 1.1 * z), tags="static")
        if z >= 0.52:
            self.canvas.create_oval(sx - gr * 0.48, gy - gr, sx + gr * 0.48, gy + gr, outline="#d4d9f7", width=max(0.7, 0.9 * z), tags="static")
            self.canvas.create_line(sx - gr, gy, sx + gr, gy, fill="#d4d9f7", width=max(0.7, 0.9 * z), tags="static")

        self.canvas.create_text(sx - 2 * z, sy + 10 * z, text="DNS", fill="#eef2ff", font=("Segoe UI", max(6, int(round(8.5 * z))), "bold"), tags="static")
        self.canvas.create_oval(sx + w - 6 * z, sy + 8 * z, sx + w - 2 * z, sy + 12 * z, fill="#38bdf8" if active else "#ef4444", outline="", tags="static")

    def _draw_router_icon(self, sx: float, sy: float, z: float, active: bool, in_path: bool):
        """Pastel 3D Cisco-Tarzı Silindir Router + Yön Okları ve Ön LED'ler."""
        rx, ry, hb = 23 * z, 9.5 * z, 14 * z
        sw = max(0.8, 1.4 * z)
        if not active:
            top_c, body_c, out_c = "#a8b2bd", "#7d8896", "#475569"
        elif in_path:
            top_c, body_c, out_c = "#68baa3", "#499680", "#28594b"
        else:
            top_c, body_c, out_c = "#7ca7cc", "#5782a8", "#365570"

        self.canvas.create_oval(sx - rx + 2 * z, sy + hb - ry + 3 * z, sx + rx + 2 * z, sy + hb + ry + 3 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_oval(sx - rx, sy + hb - ry, sx + rx, sy + hb + ry, fill=body_c, outline=out_c, width=sw, tags="static")
        self.canvas.create_rectangle(sx - rx, sy, sx + rx, sy + hb, fill=body_c, outline="", tags="static")
        self.canvas.create_line(sx - rx, sy, sx - rx, sy + hb, fill=out_c, width=sw, tags="static")
        self.canvas.create_line(sx + rx, sy, sx + rx, sy + hb, fill=out_c, width=sw, tags="static")
        self.canvas.create_oval(sx - rx, sy - ry, sx + rx, sy + ry, fill=top_c, outline=out_c, width=sw, tags="static")

        arr = (max(3, int(5 * z)), max(4, int(6 * z)), max(2, int(3 * z)))
        aw = max(1.0, 1.6 * z)
        self.canvas.create_line(sx - 11 * z, sy, sx + 11 * z, sy, fill="#f8fafc", width=aw, arrow=tk.BOTH, arrowshape=arr, tags="static")
        self.canvas.create_line(sx, sy - 5.5 * z, sx, sy + 5.5 * z, fill="#f8fafc", width=aw, arrow=tk.BOTH, arrowshape=arr, tags="static")

        if z >= 0.55:
            for ox in (-7 * z, 0, 7 * z):
                led_c = "#4ade80" if active else "#ef4444"
                self.canvas.create_oval(sx + ox - 1.5 * z, sy + hb - 1 * z, sx + ox + 1.5 * z, sy + hb + 2 * z, fill=led_c, outline="", tags="static")

    def _draw_switch_icon(self, sx: float, sy: float, z: float, active: bool):
        """Pastel 3D Rack Switch Kasası + RJ45 Port Yuvaları ve Oklar."""
        w, h = 23 * z, 11 * z
        depth = 6 * z
        sw = max(0.8, 1.3 * z)
        bezel_c = "#84b0cc" if active else "#a8b2bd"
        side_c = "#5683a1" if active else "#64707d"
        front_c = "#3f6985" if active else "#7d8896"
        out_c = "#2a475c" if active else "#475569"

        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 4 * z, sx + w + depth + 3 * z, sy + h + 4 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_polygon(
            sx - w, sy - h, sx - w + depth, sy - h - depth, sx + w + depth, sy - h - depth, sx + w, sy - h,
            fill=bezel_c, outline=out_c, width=sw, tags="static",
        )
        self.canvas.create_polygon(
            sx + w, sy - h, sx + w + depth, sy - h - depth, sx + w + depth, sy + h - depth, sx + w, sy + h,
            fill=side_c, outline=out_c, width=sw, tags="static",
        )
        self.canvas.create_rectangle(sx - w, sy - h, sx + w, sy + h, fill=front_c, outline=out_c, width=sw, tags="static")

        arr = (max(3, int(4.5 * z)), max(4, int(5.5 * z)), max(2, int(2.5 * z)))
        aw = max(1.0, 1.4 * z)
        self.canvas.create_line(sx - 13 * z, sy - 4 * z, sx + 13 * z, sy - 4 * z, fill="#f8fafc", width=aw, arrow=tk.LAST, arrowshape=arr, tags="static")
        self.canvas.create_line(sx + 13 * z, sy + 1 * z, sx - 13 * z, sy + 1 * z, fill="#f8fafc", width=aw, arrow=tk.LAST, arrowshape=arr, tags="static")

        if z >= 0.55:
            for idx in range(6):
                px = sx - 16.5 * z + idx * 6.2 * z
                py = sy + 5.5 * z
                self.canvas.create_rectangle(px, py, px + 4.2 * z, py + 3.5 * z, fill="#1e293b", outline="#94a3b8", width=max(0.5, 0.7 * z), tags="static")
                if idx < 4:
                    led = "#4ade80" if active else "#ef4444"
                    self.canvas.create_oval(px + 1 * z, py - 2.3 * z, px + 3 * z, py - 0.5 * z, fill=led, outline="", tags="static")

    def _draw_hub_icon(self, sx: float, sy: float, z: float, active: bool):
        """Pastel 3D Terakota/Amber Hub Kutusu + Portlar."""
        w, h = 22 * z, 11 * z
        depth = 5.5 * z
        sw = max(0.8, 1.3 * z)
        bezel_c = "#dba37d" if active else "#a8b2bd"
        side_c = "#b37b56" if active else "#64707d"
        front_c = "#966342" if active else "#7d8896"
        out_c = "#664028" if active else "#475569"

        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 4 * z, sx + w + depth + 3 * z, sy + h + 4 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_polygon(
            sx - w, sy - h, sx - w + depth, sy - h - depth, sx + w + depth, sy - h - depth, sx + w, sy - h,
            fill=bezel_c, outline=out_c, width=sw, tags="static",
        )
        self.canvas.create_polygon(
            sx + w, sy - h, sx + w + depth, sy - h - depth, sx + w + depth, sy + h - depth, sx + w, sy + h,
            fill=side_c, outline=out_c, width=sw, tags="static",
        )
        self.canvas.create_rectangle(sx - w, sy - h, sx + w, sy + h, fill=front_c, outline=out_c, width=sw, tags="static")

        arr = (max(3, int(4.5 * z)), max(4, int(5.5 * z)), max(2, int(2.5 * z)))
        self.canvas.create_line(sx - 13 * z, sy - 3 * z, sx + 13 * z, sy - 3 * z, fill="#fef3c7", width=max(1.0, 1.5 * z), arrow=tk.BOTH, arrowshape=arr, tags="static")
        self.canvas.create_text(sx, sy + 4.5 * z, text="HUB", fill="#fef3c7", font=("Segoe UI", max(6, int(round(7.5 * z))), "bold"), tags="static")

    def _draw_ap_icon(self, sx: float, sy: float, z: float, active: bool):
        """Pastel 3D Çift Antenli Kablosuz Access Point + WiFi Dalgaları."""
        w, h = 21 * z, 10 * z
        depth = 5 * z
        sw = max(0.8, 1.3 * z)
        bezel_c = "#a696d1" if active else "#a8b2bd"
        side_c = "#7b6ba8" if active else "#64707d"
        front_c = "#61518c" if active else "#7d8896"
        out_c = "#423663" if active else "#475569"

        # Çift Anten
        ant_c = "#4c3e73" if active else "#64707d"
        for ax in (sx - 13 * z, sx + 15 * z):
            self.canvas.create_line(ax, sy - h - 2 * z, ax, sy - h - 16 * z, fill=ant_c, width=max(1.4, 2.2 * z), capstyle=tk.ROUND, tags="static")
            self.canvas.create_oval(ax - 2 * z, sy - h - 18 * z, ax + 2 * z, sy - h - 14 * z, fill="#a78bfa" if active else "#94a3b8", outline="", tags="static")

        # WiFi Dalgaları
        wave_c = "#8b79c2" if active else "#94a3b8"
        self.canvas.create_arc(sx - 10 * z, sy - h - 20 * z, sx + 10 * z, sy - h - 4 * z, start=35, extent=110, style=tk.ARC, outline=wave_c, width=max(1.0, 1.6 * z), tags="static")
        if z >= 0.55:
            self.canvas.create_arc(sx - 15 * z, sy - h - 25 * z, sx + 15 * z, sy - h - 3 * z, start=35, extent=110, style=tk.ARC, outline=wave_c, width=max(0.9, 1.3 * z), tags="static")

        # 3D Kasa
        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 4 * z, sx + w + depth + 3 * z, sy + h + 4 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_polygon(
            sx - w, sy - h, sx - w + depth, sy - h - depth, sx + w + depth, sy - h - depth, sx + w, sy - h,
            fill=bezel_c, outline=out_c, width=sw, tags="static",
        )
        self.canvas.create_polygon(
            sx + w, sy - h, sx + w + depth, sy - h - depth, sx + w + depth, sy + h - depth, sx + w, sy + h,
            fill=side_c, outline=out_c, width=sw, tags="static",
        )
        self.canvas.create_rectangle(sx - w, sy - h, sx + w, sy + h, fill=front_c, outline=out_c, width=sw, tags="static")
        self.canvas.create_text(sx - 2 * z, sy, text="AP", fill="#f5f3ff", font=("Segoe UI", max(6, int(round(8.5 * z))), "bold"), tags="static")
        self.canvas.create_oval(sx + w - 6 * z, sy - 2 * z, sx + w - 2 * z, sy + 2 * z, fill="#4ade80" if active else "#ef4444", outline="", tags="static")

    def _draw_client_icon(self, sx: float, sy: float, z: float, active: bool):
        """Pastel Masaüstü PC İkonu."""
        w, h = 18 * z, 12 * z
        sw = max(0.8, 1.3 * z)
        frame_c = "#4a5568" if active else "#7d8896"
        scr_c = "#d6e8f7" if active else "#cbd5e1"
        self.canvas.create_rectangle(sx - w + 2.5 * z, sy - h + 3 * z, sx + w + 2.5 * z, sy + h + 3 * z, fill="#dce3ec", outline="", tags="static")
        self.canvas.create_rectangle(sx - w, sy - h, sx + w, sy + h, fill=frame_c, outline="#2d3748", width=sw, tags="static")
        self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 3 * z, sx + w - 3 * z, sy + h - 3 * z, fill=scr_c, outline="", tags="static")
        if active and z >= 0.55:
            self.canvas.create_rectangle(sx - w + 3 * z, sy - h + 3 * z, sx + w - 3 * z, sy - h + 6 * z, fill="#9cc3e6", outline="", tags="static")
        self.canvas.create_rectangle(sx - 3.5 * z, sy + h, sx + 3.5 * z, sy + h + 4 * z, fill="#64748b", outline="", tags="static")
        self.canvas.create_rectangle(sx - 10 * z, sy + h + 4 * z, sx + 10 * z, sy + h + 7 * z, fill="#4a5568", outline="", tags="static")

    def _draw_device_icon(self, dev, sx: float, sy: float):
        z = self.zoom
        dtype = dev.device_type
        is_sel = dev.name == self.selected_device_name
        is_pend = dev.name in (self.pending_connect_src, self.pending_pdu_src)
        in_path = dev.name in self.highlighted_path

        ring_col = "#f59e0b" if is_pend else ("#0284c7" if is_sel else ("#16a34a" if in_path else None))
        if ring_col:
            rr = 35 * z
            dash_pat = (max(2, int(4 * z)), max(2, int(3 * z)))
            self.canvas.create_oval(sx - rr, sy - rr, sx + rr, sy + rr, outline=ring_col, width=max(1.5, 2.4 * z), dash=dash_pat, tags="static")

        if dtype == "ROUTER":
            self._draw_router_icon(sx, sy, z, dev.active, in_path)
        elif dtype == "SWITCH":
            self._draw_switch_icon(sx, sy, z, dev.active)
        elif dtype == "HUB":
            self._draw_hub_icon(sx, sy, z, dev.active)
        elif dtype == "REMOTE_ACCESS_POINT":
            self._draw_ap_icon(sx, sy, z, dev.active)
        elif dtype == "DHCP_SERVER":
            self._draw_dhcp_server_icon(sx, sy, z, dev.active)
        elif dtype == "DNS_SERVER":
            self._draw_dns_server_icon(sx, sy, z, dev.active)
        else:
            self._draw_client_icon(sx, sy, z, dev.active)

        # İsim & IP rozeti
        prim = dev.get_primary_interface()
        ip_str = prim.ip_address if prim and prim.ip_address else ""
        if not ip_str:
            for iface in dev.get_all_interfaces():
                if iface.ip_address:
                    ip_str = iface.ip_address
                    break

        lbl_y = sy + 31 * z
        font_sz = max(6, int(round(9 * z)))
        name_txt = dev.name if dev.active else f"{dev.name} (KAPALI)"
        bw = max(len(name_txt) * 4.2, len(ip_str) * 3.8) * z + 10 * z
        bh = (18 if ip_str else 10) * z
        self.canvas.create_rectangle(sx - bw, lbl_y - 7 * z, sx + bw, lbl_y + bh, fill="#fbfcfd", outline="#d5dde6", width=1, tags="static")
        self.canvas.create_text(sx, lbl_y, text=name_txt, fill="#334155" if dev.active else "#dc2626", font=("Segoe UI", font_sz, "bold"), tags="static")
        if ip_str:
            self.canvas.create_text(sx, lbl_y + 12 * z, text=ip_str, fill="#64748b", font=("Consolas", max(6, font_sz - 1)), tags="static")

    def _draw_workspace(self):
        self.canvas.delete("all")
        self._draw_grid()

        path_edges = {
            frozenset((self.highlighted_path[i], self.highlighted_path[i + 1]))
            for i in range(len(self.highlighted_path) - 1)
        }

        for rec in self.link_records:
            d1, d2 = rec["d1"], rec["d2"]
            if d1 not in self.positions or d2 not in self.positions:
                continue
            x1, y1 = self.world_to_screen(*self.positions[d1])
            x2, y2 = self.world_to_screen(*self.positions[d2])
            if1, if2 = rec["if1"], rec["if2"]
            is_up = if1.oper_up and if2.oper_up
            is_path = frozenset((d1, d2)) in path_edges and is_up

            cat = get_cable_category(rec["cable_type"])
            st = CABLE_STYLE.get(cat, CABLE_STYLE["COPPER"])
            scaled_dash = tuple(max(2, int(v * self.zoom)) for v in st["dash"]) if st["dash"] else None

            if is_path:
                self.canvas.create_line(x1, y1, x2, y2, fill="#bbf7d0", width=max(5, 8.5 * self.zoom), capstyle=tk.ROUND, tags="static")
                self.canvas.create_line(x1, y1, x2, y2, fill="#16a34a", width=max(2.0, 3.0 * self.zoom), capstyle=tk.ROUND, tags="static")
            else:
                if rec["cable_type"] != "WLAN":
                    self.canvas.create_line(x1, y1, x2, y2, fill="#e2e8f0", width=max(2.8, 4.4 * self.zoom), capstyle=tk.ROUND, tags="static")
                line_col = st["color"] if is_up else "#b0bac7"
                self.canvas.create_line(x1, y1, x2, y2, fill=line_col, width=max(1.4, 2.2 * self.zoom), dash=scaled_dash, capstyle=tk.ROUND, tags="static")

            self._draw_link_led(x1, y1, x2, y2, is_up)
            self._draw_link_led(x2, y2, x1, y1, is_up)

            seg_len = math.hypot(x2 - x1, y2 - y1)
            if self.zoom >= 0.65 and seg_len >= 85 * self.zoom and rec["cable_type"] != "WLAN":
                mx, my = (x1 + x2) / 2, (y1 + y2) / 2
                txt = f"{rec['cable_type']} · {rec['cost']}"
                tw = len(txt) * 3.1 * self.zoom + 7 * self.zoom
                self.canvas.create_rectangle(mx - tw, my - 13 * self.zoom, mx + tw, my - 1.5 * self.zoom, fill="#fbfcfd", outline="#d5dde6", tags="static")
                self.canvas.create_text(mx, my - 7.5 * self.zoom, text=txt, fill="#475569", font=("Consolas", max(6, int(round(7.5 * self.zoom)))), tags="static")

        for dev in self.devices:
            if dev.name in self.positions:
                sx, sy = self.world_to_screen(*self.positions[dev.name])
                self._draw_device_icon(dev, sx, sy)

        self._draw_legend_card()
        if self._active_animations:
            self._draw_packet_animations()

    def _draw_packet_animations(self):
        self.canvas.delete("packet_anim")
        for anim in self._active_animations:
            if anim["src"] not in self.positions or anim["dst"] not in self.positions:
                continue
            x1, y1 = self.world_to_screen(*self.positions[anim["src"]])
            x2, y2 = self.world_to_screen(*self.positions[anim["dst"]])
            t = anim["progress"]
            px = x1 + (x2 - x1) * t
            py = y1 + (y2 - y1) * t

            # Hareket izi (motion trail)
            trail_t = max(0.0, t - 0.14)
            tx = x1 + (x2 - x1) * trail_t
            ty = y1 + (y2 - y1) * trail_t
            self.canvas.create_line(tx, ty, px, py, fill=anim["color"], width=max(2.5, 4.0 * self.zoom), capstyle=tk.ROUND, tags="packet_anim")

            # Dış parlama halkası
            hr = 15 * self.zoom
            self.canvas.create_oval(px - hr, py - hr, px + hr, py + hr, outline=anim["color"], width=max(1.0, 1.6 * self.zoom), tags="packet_anim")

            # Zarf
            ew, eh = 11 * self.zoom, 7.5 * self.zoom
            self.canvas.create_rectangle(px - ew, py - eh, px + ew, py + eh, fill=anim["color"], outline="#2d3748", width=max(0.9, 1.3 * self.zoom), tags="packet_anim")
            self.canvas.create_line(px - ew, py - eh, px, py + 1.5 * self.zoom, px + ew, py - eh, fill="#ffffff", width=max(0.9, 1.3 * self.zoom), tags="packet_anim")

            # Protokol etiketi
            tw = max(18, len(anim["tag"]) * 3.4) * self.zoom
            ly = py - eh - 10 * self.zoom
            self.canvas.create_rectangle(px - tw, ly - 6 * self.zoom, px + tw, ly + 6 * self.zoom, fill="#2d3748", outline=anim["color"], width=1, tags="packet_anim")
            self.canvas.create_text(px, ly, text=anim["tag"], fill="#ffffff", font=("Segoe UI", max(6, int(round(7.5 * self.zoom))), "bold"), tags="packet_anim")

    # ------------------------------------------------------------------ #
    # Sol Tık Fare Etkileşimleri
    # ------------------------------------------------------------------ #
    def _find_device_at(self, sx: float, sy: float) -> Optional[str]:
        hit_r = 28 * self.zoom
        for name, (wx, wy) in self.positions.items():
            dx, dy = self.world_to_screen(wx, wy)
            if math.hypot(sx - dx, sy - dy) <= hit_r:
                return name
        return None

    def _find_link_at(self, sx: float, sy: float) -> Optional[dict]:
        for rec in self.link_records:
            x1, y1 = self.world_to_screen(*self.positions[rec["d1"]])
            x2, y2 = self.world_to_screen(*self.positions[rec["d2"]])
            dx, dy = x2 - x1, y2 - y1
            if dx == 0 and dy == 0:
                continue
            t = max(0.0, min(1.0, ((sx - x1) * dx + (sy - y1) * dy) / (dx * dx + dy * dy)))
            proj_x, proj_y = x1 + t * dx, y1 + t * dy
            if math.hypot(sx - proj_x, sy - proj_y) <= 10:
                return rec
        return None

    def _on_canvas_left_down(self, event):
        mode = self.tool_mode.get()

        if mode == "ADD_DEVICE" and self.pending_add_type:
            wx, wy = self.screen_to_world(event.x, event.y)
            dev = self._create_device(self.pending_add_type, wx, wy)
            self.selected_device_name = dev.name
            self._set_mode("SELECT")
            self._refresh_properties_view()
            self._draw_workspace()
            self._log_info(f"Cihaz eklendi: {dev.name} ({dev.device_type})")
            return

        if mode == "SELECT":
            hit = self._find_device_at(event.x, event.y)
            if hit:
                self.dragging_node = hit
                self.selected_device_name = hit
                self._refresh_properties_view()
                self._draw_workspace()
                self.status_var.set(f"{hit} seçildi.")
            else:
                self._on_pan_start(event)
            return

        if mode == "CONNECT":
            hit = self._find_device_at(event.x, event.y)
            if not hit:
                return
            if self.pending_connect_src is None:
                self.pending_connect_src = hit
                self.status_var.set(f"1. cihaz seçildi ({hit}). 2. cihaza tıklayın...")
                self._draw_workspace()
            else:
                src = self.pending_connect_src
                self.pending_connect_src = None
                try:
                    dist = float(self.distance_var.get())
                    self._connect_devices(src, hit, self.cable_var.get(), dist)
                    self.recalculate_routes_and_compare()
                    self._log_info(f"Bağlantı oluşturuldu: {src} <-> {hit}")
                except ValueError as exc:
                    messagebox.showerror("Bağlantı Hatası", str(exc))
                self._draw_workspace()
            return

        if mode == "DELETE_LINK":
            rec = self._find_link_at(event.x, event.y)
            if rec is not None:
                self._disconnect_link_record(rec)
                self.recalculate_routes_and_compare()
                self._refresh_properties_view()
                self._draw_workspace()
                self._log_info(f"Bağlantı kesildi: {rec['d1']} <-> {rec['d2']}")
            return

        if mode == "DELETE_DEVICE":
            hit = self._find_device_at(event.x, event.y)
            if hit:
                self._delete_device_and_redraw(hit)
            return

        if mode == "SEND_PDU":
            hit = self._find_device_at(event.x, event.y)
            if not hit:
                return
            if self.pending_pdu_src is None:
                self.pending_pdu_src = hit
                self.status_var.set(f"Kaynak seçildi ({hit}). Hedef cihaza tıklayın...")
                self._draw_workspace()
            else:
                src_name = self.pending_pdu_src
                self.pending_pdu_src = None
                dst_dev = self.device_map[hit]
                dst_iface = dst_dev.get_primary_interface() or next((i for i in dst_dev.get_all_interfaces() if i.ip_address), None)
                if dst_iface is None or not dst_iface.ip_address:
                    messagebox.showwarning("Uyarı", f"{hit} cihazının henüz bir IP adresi yok.")
                    self._draw_workspace()
                    return
                self.tx_src_var.set(src_name)
                self.tx_type_var.set("UNICAST")
                self.tx_dst_var.set(dst_iface.ip_address)
                self._send_custom_traffic(auto_play=True)
                self._set_mode("SELECT")

    def _on_canvas_left_drag(self, event):
        if self.tool_mode.get() == "SELECT":
            if self.dragging_node is not None:
                wx, wy = self.screen_to_world(event.x, event.y)
                self.positions[self.dragging_node] = [wx, wy]
                self._draw_workspace()
            elif self._pan_start is not None:
                self._on_pan_drag(event)

    def _on_canvas_left_up(self, event):
        self.dragging_node = None
        if self._pan_start is not None:
            self._on_pan_end(event)

    def _on_canvas_double_click(self, event):
        hit = self._find_device_at(event.x, event.y)
        if hit:
            self.selected_device_name = hit
            self._refresh_properties_view()
            self._open_floating_device_window()


def launch_gui():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    PacketTracerSimulatorGUI(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
