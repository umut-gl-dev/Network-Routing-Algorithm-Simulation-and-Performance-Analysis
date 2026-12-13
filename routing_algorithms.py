import time
from router import Router


def _is_link_operational(port) -> bool:
    """Iki uclu baglantinin hem yerel hem karsi port acisindan aktif oldugunu dogrular."""
    return (
        port is not None
        and port.oper_up
        and port.peer is not None
        and port.peer.oper_up
    )


def build_network_graph(routers):
    graph = {}
    for i in routers:
        graph[i.name] = []
        for port in i.get_all_interfaces():
            if _is_link_operational(port) and port.peer.device.device_type == "ROUTER":
                graph[i.name].append((port.peer.device.name, port.cost, port.name, port.peer.ip_address))

    return graph
    
def dijkstra(graph, start):
    if start not in graph:
        return {}, {}
    distances = {}
    previous = {}
    for node in graph:
        distances[node] = float("inf")
        previous[node] = None

    distances[start] = 0
    unvisited = list(graph.keys())

    while unvisited:
        current = min(unvisited, key=lambda node: distances[node])
        unvisited.remove(current)

        if distances[current] == float("inf"):#router ulaşamadığından döngüyü kırarara 
            break

        for neighbor, cost, port_name, neighbor_ip in graph[current]:
            new_distance = round(distances[current] + cost, 4)
            if new_distance < distances[neighbor]:
                distances[neighbor] = new_distance
                previous[neighbor] = current

    return distances, previous

def bellman_ford(graph, start):
    if start not in graph:
        return {}, {}
    distances = {}
    previous = {}
    for node in graph:
        distances[node] = float("inf")
        previous[node] = None

    distances[start] = 0

    for _ in range(len(graph) - 1):
        for current in graph:
            if distances[current] == float("inf"):  # router ulaşamadığından atlar
                continue

            for neighbor, cost, port_name, neighbor_ip in graph[current]:
                new_distance = round(distances[current] + cost, 4)
                if new_distance < distances[neighbor]:
                    distances[neighbor] = new_distance
                    previous[neighbor] = current

    return distances, previous
def floyd_warshall(graph, start=None):
    distances = {}
    previous = {}

    for i in graph:
        distances[i] = {}
        previous[i] = {}
        for j in graph:
            if i == j:
                distances[i][j] = 0
            else:
                distances[i][j] = float("inf")
            previous[i][j] = None

    for u in graph:
        for neighbor, cost, port_name, neighbor_ip in graph[u]:
            if cost < distances[u][neighbor]:
                distances[u][neighbor] = cost
                previous[u][neighbor] = u

    for k in graph:
        for i in graph:
            for j in graph:
                if distances[i][k] == float("inf") or distances[k][j] == float("inf"):
                    continue
                new_distance = round(distances[i][k] + distances[k][j], 4)
                if new_distance < distances[i][j]:
                    distances[i][j] = new_distance
                    previous[i][j] = previous[k][j]

    if start is not None:
        if start not in graph:
            return {}, {}
        return distances[start], previous[start]
    return distances, previous


def get_shortest_path(previous, start, end):
    if end not in previous:
        return []

    path = []
    current = end
    while current is not None:
        path.append(current)
        if current == start:
            break
        current = previous[current]

    path.reverse()
    if len(path) > 0 and path[0] == start:
        return path
    return []
    
def update_all_routing_tables(routers, algorithm="DIJKSTRA"):
    algorithm = algorithm.upper()
    graph = build_network_graph(routers)

    for r in routers:
        r.clear_routes()

    start_time = time.perf_counter()

    all_distances = None
    all_previous = None
    if algorithm == "FLOYD_WARSHALL":
        all_distances, all_previous = floyd_warshall(graph)

    computed = {}
    for src_router in routers:
        if algorithm == "DIJKSTRA":
            distances, previous = dijkstra(graph, src_router.name)
        elif algorithm == "BELLMAN_FORD":
            distances, previous = bellman_ford(graph, src_router.name)
        elif algorithm == "FLOYD_WARSHALL":
            distances = all_distances[src_router.name]
            previous = all_previous[src_router.name]
        else:
            raise ValueError(f"Bilinmeyen algoritma: {algorithm}")
        computed[src_router.name] = (distances, previous)

    elapsed_ms = (time.perf_counter() - start_time) * 1000.0

    for src_router in routers:
        distances, previous = computed[src_router.name]
        own_networks = set()
        for entry in src_router.routing_table:
            if entry.protocol != "CONNECTED":
                continue
            port = src_router.get_interface(entry.interface_name)
            if _is_link_operational(port):
                own_networks.add((entry.network, entry.subnet_mask))

        best_remote_routes = {}

        for dst_router in routers:
            if src_router.name == dst_router.name:
                continue

            path = get_shortest_path(previous, src_router.name, dst_router.name)
            if len(path) < 2:
                continue

            first_hop_name = path[1]
            total_cost = distances[dst_router.name]

            best_link = None
            for neighbor, cost, port_name, neighbor_ip in graph[src_router.name]:
                if neighbor == first_hop_name:
                    if best_link is None or cost < best_link[0]:
                        best_link = (cost, port_name, neighbor_ip)

            if best_link is None:
                continue

            _, out_port_name, next_hop_ip = best_link

            for entry in dst_router.routing_table:
                if entry.protocol != "CONNECTED":
                    continue
                port = dst_router.get_interface(entry.interface_name)
                if not _is_link_operational(port):
                    continue
                net_key = (entry.network, entry.subnet_mask)
                if net_key in own_networks:
                    continue
                existing = best_remote_routes.get(net_key)
                if existing is None or total_cost < existing[0]:
                    best_remote_routes[net_key] = (total_cost, out_port_name, next_hop_ip)

        for (network, subnet_mask), (metric, out_port_name, next_hop_ip) in best_remote_routes.items():
            src_router.add_route(
                network=network,
                subnet_mask=subnet_mask,
                interface_name=out_port_name,
                next_hop=next_hop_ip,
                metric=metric,
                protocol=algorithm,
            )

    return elapsed_ms


def _compute_path_breakdown(routers_by_name, path):
    breakdown = []
    cumulative = 0.0
    for idx in range(len(path) - 1):
        u_name, v_name = path[idx], path[idx + 1]
        u_router = routers_by_name.get(u_name)
        best_edge = None
        if u_router is not None:
            for port in u_router.get_all_interfaces():
                if _is_link_operational(port) and port.peer.device.name == v_name:
                    if best_edge is None or port.cost < best_edge[1]:
                        best_edge = (port.cable_type or "CAT6", port.cost)
        ctype, lcost = best_edge if best_edge is not None else ("-", 0.0)
        cumulative = round(cumulative + lcost, 4)
        breakdown.append((u_name, v_name, ctype, lcost, cumulative))
    return breakdown


def compare_algorithms(routers, start_name, end_name):
    graph = build_network_graph(routers)
    routers_by_name = {r.name: r for r in routers}
    vertex_count = len(graph)
    edge_count = sum(len(edges) for edges in graph.values())
    results = {}

    complexity_meta = {
        "DIJKSTRA": ("O(V²)", "Tek Kaynak", vertex_count * vertex_count),
        "BELLMAN_FORD": ("O(V·E)", "Tek Kaynak", max(vertex_count - 1, 0) * edge_count),
        "FLOYD_WARSHALL": ("O(V³)", "Tüm Çiftler", vertex_count ** 3),
    }

    for algo_name, func in (
        ("DIJKSTRA", dijkstra),
        ("BELLMAN_FORD", bellman_ford),
        ("FLOYD_WARSHALL", floyd_warshall),
    ):
        t0 = time.perf_counter()
        distances, previous = func(graph, start_name)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        # Tüm ağ (tüm router çiftleri) için çalışma süresi ölçümü
        t_all0 = time.perf_counter()
        if algo_name == "FLOYD_WARSHALL":
            floyd_warshall(graph)
        else:
            for r_name in graph:
                func(graph, r_name)
        all_pairs_ms = (time.perf_counter() - t_all0) * 1000.0

        path = get_shortest_path(previous, start_name, end_name)
        cost = distances.get(end_name, float("inf")) if path else float("inf")
        complexity, scope, est_ops = complexity_meta[algo_name]

        results[algo_name] = {
            "path": path,
            "cost": cost,
            "time_ms": round(elapsed_ms, 6),
            "all_pairs_ms": round(all_pairs_ms, 6),
            "complexity": complexity,
            "scope": scope,
            "est_ops": est_ops,
            "vertex_count": vertex_count,
            "edge_count": edge_count,
            "breakdown": _compute_path_breakdown(routers_by_name, path),
        }

    return results