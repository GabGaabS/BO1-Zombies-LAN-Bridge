"""Short-lived, single-peer route to the dedicated Kino test host.

The two input formats supported here are measured discovery and the direct
T5 settings request. No PlayStation session or identity is generated.
"""

from collections import Counter
import re
import select
import socket
import sys
import time

if __package__:
    from . import discovery, framed
else:
    import discovery
    import framed


SERVER = ("127.0.0.1", 28963)
LOCAL_CLIENT = ("127.0.0.1", 28960)
REQUEST = discovery.OOB + b"connectReq"
RESPONSE = discovery.OOB + b"connectRes"
DISCONNECT = discovery.OOB + b"disconnect"
WINDOW_SECONDS = 120
SELECTION_SECONDS = 30
MAX_PACKETS = 20_000
MAX_BYTES = 32 * 1024 * 1024
MAX_LISTINGS = 60
PREVIEW_SECONDS = 15
PREVIEW_LIMIT = 3
SEARCH_WAIT_SECONDS = 45


def settings_format(payload):
    """Classify the public settings prefix without retaining trailing data."""
    if not payload.startswith(RESPONSE) or not len(RESPONSE) + 1 < len(payload) <= 1024:
        return None
    body = payload[len(RESPONSE):]
    if body[:1] not in (b" ", b"\n", b"\x00") or not body.strip(b" \r\n\x00"):
        return None
    # The dedicated T5 test host prepends an empty argument and its hostname.
    # Only this exact prefix and packet length were observed on occupied Kino.
    if len(payload) == 82 and body.startswith(b' "" "T5ZR-local-test" "zombie_theater" "zom" '):
        return "quoted_test_host"
    # The offline T5 client answers from the menu, even with Kino selected.
    # Ignore the host label. This shape never authorizes gameplay transport.
    if re.match(rb' "" "[^"\r\n\x00]{1,63}" "frontend" "zom"(?=[ \r\n\x00]|$)', body):
        return "frontend_zombies"
    if body.lstrip(b" ").startswith(b'"'):
        style = "quoted"
        pair = re.match(rb' +"([A-Za-z0-9_]{1,63})" +"([A-Za-z0-9_]{1,63})"(?=[ \r\n\x00]|$)', body)
    else:
        style = "plain"
        pair = re.match(rb'[ \n]+([A-Za-z0-9_]{1,63})[ \n]+([A-Za-z0-9_]{1,63})(?=[ \r\n\x00]|$)', body)
    if not pair:
        return "unclassified"
    if pair.groups() == (b"zombie_theater", b"zom"):
        return style
    if pair.groups() == (b"zom", b"zombie_theater"):
        return "reversed"
    return "other_pair"


def settings_shape(payload):
    layout = settings_format(payload)
    if layout in ("quoted", "plain", "quoted_test_host"):
        return "kino_zombies"
    return "other_pair" if layout == "reversed" else layout


class Window:
    """Process one peer and one upstream. One datagram can produce at most one send."""

    def __init__(self, started, reference, listing, *, preview=False, wait_for_search=False):
        if preview and listing is None:
            raise ValueError("the discovery preview requires a listing")
        if wait_for_search and not preview:
            raise ValueError("only a preview may wait for the first search")
        self.preview = preview
        self.wait_for_search = wait_for_search
        self.deadline = started + (SEARCH_WAIT_SECONDS if wait_for_search else
                                   PREVIEW_SECONDS if preview else WINDOW_SECONDS)
        self.reference = reference
        self.listing = listing  # None only for the loopback T5 client control.
        self.phase = "waiting"
        self.stop = None
        self.next_query = started
        self.selected_until = started
        self.pending_until = started
        self.counts = Counter()
        self.settings = None
        self.settings_bytes = None
        self.packets = self.total_bytes = 0
        self.rate_start = started
        self.rate_count = 0

    def tick(self, now):
        if self.stop:
            return
        if now >= self.deadline:
            self.stop = "duration"
        elif self.phase in ("discovery", "check_host", "settings") and now >= self.pending_until:
            # Never reuse the same socket for a later request after a timeout.
            # A late reply cannot be distinguished by the constant search label.
            self.stop = self.phase + "_timeout"

    def receive(self, now, side, data):
        self.tick(now)
        if self.stop:
            return None
        if side not in ("client", "server", "foreign", "other_port"):
            raise ValueError("unexpected route")
        self.packets += 1
        self.total_bytes += len(data)
        if self.packets > MAX_PACKETS or self.total_bytes > MAX_BYTES:
            self.stop = "traffic_limit"
            return None
        if now - self.rate_start >= 1:
            self.rate_start, self.rate_count = now, 0
        self.rate_count += 1
        if self.rate_count > 250:
            self.stop = "rate_limit"
            return None
        if side == "other_port":
            self.counts["same_ip_other_port"] += 1
            return None
        if side == "foreign" or not data:
            return None
        if self.phase == "transport":
            if side == "client" and discovery.t5_query(data) is not None:
                self.counts["search_during_transport"] += 1
                return None
            # The dedicated host sees a loopback source. Keep LAN admin commands off this path.
            if side == "client" and self.listing is not None and data.startswith(discovery.OOB):
                if data not in (DISCONNECT, REQUEST) and not re.match(
                        rb"^\xff{4}(?:getchallenge|connect)(?=[ \n]|$)", data):
                    self.counts["blocked_commands"] += 1
                    return None
            if data == DISCONNECT:
                self.stop = "disconnect"
            self.counts[side + "_transport"] += 1
            return ("server" if side == "client" else "client", data)
        if side == "server":
            return self._server(now, data)
        return self._client(now, data)

    def _client(self, now, data):
        if data == DISCONNECT:
            self.stop = "client_disconnect"
            return None
        if self.preview and data == REQUEST:
            self.counts["request_during_preview"] += 1
            return None
        if self.phase == "discovery" and data == REQUEST and now < self.selected_until:
            # A pending refresh also checks the previous selection against the host.
            self.counts["direct_requests"] += 1
            self.phase = "check_host"
            return None
        if self.phase != "waiting":
            self.counts["while_pending"] += 1
            return None
        if data == REQUEST:
            if self.listing is not None and now >= self.selected_until:
                self.counts["request_without_recent_listing"] += 1
                return None
            self.counts["direct_requests"] += 1
            # Recheck the test profile and occupancy before the first join
            # packet, even when the player selected a listing immediately.
            self.phase = "check_host"
        elif self.listing is not None and discovery.t5_query(data) is not None:
            if self.wait_for_search:
                self.wait_for_search = False
                self.deadline = now + PREVIEW_SECONDS
            limit = PREVIEW_LIMIT if self.preview else MAX_LISTINGS
            if now < self.next_query or self.counts["listings"] >= limit:
                self.counts["limited_searches"] += 1
                return None
            self.next_query = now + 1
            self.counts["searches"] += 1
            self.phase = "discovery"
        else:
            if data.startswith(b"\x00\x04" + discovery.OOB):
                self.counts["unknown_framed_messages"] += 1
            else:
                self.counts["other_client_messages"] += 1
            return None
        self.pending_until = now + discovery.WINDOW_SECONDS
        return "server", discovery.T5_QUERY

    def _server(self, now, data):
        if self.phase == "waiting":
            self.counts["unsolicited_replies"] += 1
            return None
        if data == DISCONNECT:
            self.stop = "host_disconnect"
            return ("client", data) if self.phase == "settings" else None
        if self.phase == "settings":
            shape = settings_shape(data)
            if shape is None:
                self.counts["unexpected_replies"] += 1
                return None
            self.settings = shape
            self.settings_bytes = len(data)
            if shape != "kino_zombies":
                self.stop = "settings_mismatch" if shape == "other_pair" else "unverified_settings"
                return None
            self.phase = "transport"
            return "client", data
        if data != self.reference:
            self.stop = "host_changed"
            return None
        if self.phase == "check_host":
            self.phase = "settings"
            self.pending_until = now + discovery.WINDOW_SECONDS
            return "server", REQUEST
        self.phase = "waiting"
        self.selected_until = now + SELECTION_SECONDS
        self.counts["listings"] += 1
        return "client", self.listing

    def report(self):
        return {"mode": "local_control" if self.listing is None else "lan_window",
                "phase": self.phase, "stop_reason": self.stop, "counts": dict(self.counts),
                "settings_shape": self.settings, "settings_bytes": self.settings_bytes,
                "compatibility_established": False}


class Occupancy:
    """Sample the same test host separately, never using the guest's UDP flow."""

    def __init__(self, sock, reference):
        self.sock = sock
        self.expected = discovery.fields(reference, framed=False)
        self.initial, _ = discovery.seats(self.expected)
        self.next_poll = 0
        self.until = None
        self.samples = 0
        self.peak = None
        self.error = None

    def poll(self, now):
        if self.error:
            return
        if self.until is not None:
            if now >= self.until:
                self.error = "timeout"
            return
        if now >= self.next_poll:
            try:
                self.sock.send(discovery.T5_QUERY)
            except OSError:
                self.error = "network_error"
                return
            self.next_poll = now + 5
            self.until = now + discovery.WINDOW_SECONDS

    def read(self, now):
        try:
            data = self.sock.recv(65535)
            if self.until is None or now >= self.until:
                self.error = "unexpected_or_late_reply"
                return
            values = discovery.fields(data, framed=False)
            clients, _ = discovery.seats(values)
        except OSError:
            self.error = "network_error"
            return
        except ValueError:
            self.error = "invalid_reply"
            return
        if values != {**self.expected, b"clients": values[b"clients"]}:
            self.error = "host_changed"
            return
        self.until = None
        self.samples += 1
        self.peak = max(self.peak or 0, clients)

    def report(self):
        return {"initial": self.initial, "peak_observed": self.peak,
                "samples": self.samples, "error": self.error}


def serve(front, upstream, peer, state, monitor=None, *, discovery_target=None):
    """Use one connected upstream for the whole window. No capture file."""
    while True:
        now = time.monotonic()
        state.tick(now)
        if state.stop:
            return state.report()
        inputs = [front, upstream]
        if monitor is not None and state.phase == "transport":
            monitor.poll(now)
            if monitor.until is not None and not monitor.error:
                inputs.append(monitor.sock)
        readable, _, _ = select.select(inputs, [], [], min(0.25, state.deadline - now))
        # Drain replies that predate a new client request before issuing it.
        if state.phase == "waiting" and upstream in readable:
            readable = [upstream]
        for sock in readable:
            if monitor is not None and sock is monitor.sock:
                monitor.read(time.monotonic())
                continue
            if sock is front:
                data, source = front.recvfrom(65535)
                if source == peer:
                    side = "client"
                    if discovery_target and state.phase != "transport":
                        if discovery.t5_query(data) is not None:
                            if not discovery.valid_lan_checksum(data) or state.counts["listings"] >= PREVIEW_LIMIT:
                                state.counts["ignored_searches"] += 1
                                side = "foreign"
                        elif data not in (REQUEST, DISCONNECT):
                            if state.counts["other_arrivals"] == 0:
                                state.counts["first_other_bytes"] = len(data)
                            state.counts["other_arrivals"] += 1
                            if discovery.valid_lan_checksum(data):
                                state.counts["checked_other"] += 1
                else:
                    side = "other_port" if source[0] == peer[0] else "foreign"
            else:
                data, side = upstream.recv(65535), "server"
            action = state.receive(time.monotonic(), side, data)
            if action is not None:
                destination, payload = action
                if destination == "server":
                    if discovery_target and state.phase == "discovery":
                        time.sleep(0.1)
                        state.tick(time.monotonic())
                        if state.stop:
                            return state.report()
                    upstream.send(payload)
                elif discovery_target and side == "server" and state.phase == "waiting" and payload is state.listing:
                    front.sendto(payload, discovery_target)
                    print("Annonce Kino envoyée.", file=sys.stderr, flush=True)
                else:
                    front.sendto(payload, peer)
            if state.stop:
                return state.report()


def run(reference, listing, device, *, preview=False, public_broadcast=False):
    """The caller validates the dedicated profile and LAN route before binding."""
    if (device is None) != (listing is None):
        raise ValueError("inconsistent window mode")
    local = device is None
    peer = LOCAL_CLIENT if local else (str(device.ip), framed.PORT)
    target = None
    if public_broadcast:
        if local or preview or not 24 <= device.network.prefixlen <= 30 or device.ip.is_loopback:
            raise ValueError("invalid console network")
        if __package__:
            from . import kino
        else:
            import kino
        if (not device.ip.is_private or kino.check_route(device) != peer
                or kino.parse_t5(reference) != {**kino.PUBLIC_KINO, b"clients": b"1"}
                or listing != kino.discovery_listing(reference, discovery.T5_PROTOCOL, console_discovery=True)):
            raise ValueError("expected the public console discovery profile")
        target = (str(device.network.broadcast_address), framed.PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as front, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as status:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            front.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        front.bind(("127.0.0.1", 0) if local else ("0.0.0.0", framed.PORT))
        if target:
            front.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        upstream.connect(SERVER)
        status.connect(SERVER)
        monitor = Occupancy(status, reference)
        prompt = (f"T5 local sur UDP 28960, saisir connect 127.0.0.1:{front.getsockname()[1]}"
                  if local else "Ouvrir la recherche LAN sur la PS5")
        duration = (f"{SEARCH_WAIT_SECONDS} s pour ouvrir, puis {PREVIEW_SECONDS} s dès la première recherche"
                    if preview else f"{WINDOW_SECONDS} s maximum")
        print(f"{prompt} ({duration}).", file=sys.stderr, flush=True)
        state = Window(time.monotonic(), reference, listing, preview=preview, wait_for_search=preview)
        result = serve(front, upstream, peer, state, monitor, discovery_target=target)
        result["occupancy"] = monitor.report()
        return result
