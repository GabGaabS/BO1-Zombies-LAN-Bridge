"""Console address checks on one short-lived LAN endpoint. No payload retention."""

from collections import Counter

if __package__:
    from . import private_lobby, route_preview
else:
    import private_lobby, route_preview


def outcome(report):
    """Separate what the relay saw from what it forwarded. Never infer admission."""
    transport = report["transport"]
    rows = report.get("headers", [])

    def host_rejection(row):
        return row.get("direction") == "to_console" and row.get("session_error") == "bad_security_id"

    # headers records completed sends. The first reply can be observed but withheld.
    # Never infer a status from sizes, retries or the number of Windows reads.
    forwarded = sum(host_rejection(row) for row in rows)
    withheld = int(host_rejection(report.get("unforwarded_reply", {})))
    if forwarded or withheld:
        stage = "bad_security_id"
    elif transport["first_reply_rejected"]:
        stage = ("host_disconnect" if report.get("reply_kind") == "direct_disconnect"
                 else "first_reply_not_forwarded")
    elif not report["to_pc"]:
        stage = "request_not_forwarded"
    elif report["stop"] == "local_udp_error":
        stage = "local_udp_error"
    elif not transport["host_received"]:
        if transport["host_other_port"]:
            stage = "other_port_only"
        elif transport.get("lan_returns"):
            stage = "lan_socket_only"
        elif report["stop"] == "duration":
            stage = "no_host_reply_observed"
        else:
            stage = "incomplete_observation"
    else:
        # Only the first copy participates in the comparison of handshake turns.
        skipped = transport.get("forwarded_retries", 0)
        transcript = {**report, "headers": rows[:1] + rows[1 + skipped:]}
        stage = private_lobby.diagnostic({"listings": 1, "relay": transcript,
                                          "association_request": True})["stage"]
    result = {
        "stage": stage, "stop": report["stop"],
        "to_pc": report["to_pc"], "to_console": report["to_console"],
        "late_address_checks": report.get("late_address_checks", 0),
        "peak_check_ms": report.get("peak_check_ms"),
        **({"timing": report["timing"]} if "timing" in report else {}),
        "transport": transport,
    }
    if forwarded or withheld:
        result["bad_security_id"] = {"forwarded": forwarded, "not_forwarded": withheld}
    return result


class PartyLink:
    """Keep the caller's two endpoints fixed. Never select one from the wire."""

    def __init__(self, client, endpoint):
        self.client = client
        self.endpoint = endpoint
        self.counts = Counter()
        self.next_ack = 0

    def receive(self, packet, peer, now):
        if peer != self.client:
            if peer[0] == self.client[0]:
                self.counts["unexpected_client_port"] += 1
            return None, None
        if len(packet) == 29 and packet.startswith(b"\x0d\x02\x00"):
            ack = route_preview.address_reply(packet, peer, self.endpoint, self.client[0])
            if ack is None:
                self.counts["address_mismatch"] += 1
            elif self.counts["address_sent"] >= 6 or now < self.next_ack:
                self.counts["address_limited"] += 1
            else:
                return "address", ack
        elif route_preview.is_association_request(packet):
            if self.counts["address_sent"]:
                return "session", packet
            self.counts["session_before_address"] += 1
        else:
            self.counts["unclassified"] += 1
        return None, None

    def sent_address(self, now):
        """Only a successful write counts, never just receipt of a probe."""
        self.counts["address_sent"] += 1
        self.next_ack = now + .5

    def summary(self):
        return dict(self.counts)
