import unittest
from unittest.mock import patch

from tools.lan_bridge import observe_invitation as monitor


class ObservationTests(unittest.TestCase):
    def report(self, **replace):
        counts = dict(version=1, udp=4, indicated=4, dropped=0, reads=3, other_context=1,
                      other_dst=0, other_src=0, size16=1, known=1, mixed=0,
                      attempts=5, completed=2, plain16=1, errors=1)
        counts.update(replace)
        return monitor.compare({"invitation": "accepted"}, monitor.REPORT.pack(*counts.values()))

    def test_separates_endpoint_events_from_source_reads(self):
        report = self.report()
        self.assertEqual(report["comparison"], "game_read_observed")
        self.assertEqual(report["pc"]["reads"], 3)
        self.assertEqual(report["endpoint"]["completed"], 2)
        report = self.report(reads=0, other_context=0, size16=0)
        self.assertEqual(report["comparison"], "admission_without_observed_read")

    def test_mixed_port_or_endpoint_cannot_confirm_a_read_on_3074(self):
        for field in ("other_dst", "other_src", "mixed"):
            self.assertEqual(self.report(**{field: 1})["comparison"], "ambiguous_route")

    def test_invalid_or_unwritten_block(self):
        for field, value in (("version", 0), ("known", 2), ("size16", 4), ("plain16", 3)):
            with self.assertRaises(ValueError):
                self.report(**{field: value})

    def test_only_reads_from_the_reserved_sender_count(self):
        trial = {"exchange": {"to_pc": [16] * 4, "stage": "no_host_reply_observed"}}
        report = self.report(reads=0, size16=0, other_context=0)
        self.assertEqual(monitor.session_read({}, report), "no_16b_request_forwarded")
        self.assertEqual(monitor.session_read(trial, report), "no_attributed_16b_read")
        report = self.report(reads=1, size16=1, other_context=0)
        self.assertEqual(monitor.session_read(trial, report), "16b_read_without_observed_reply")
        trial["exchange"]["stage"] = "other_port_only"
        self.assertEqual(monitor.session_read(trial, report), "16b_read_observed")

    def test_incomplete_or_conflicting_read_counts(self):
        trial = {"exchange": {"to_pc": [16, 189, 189, 189], "stage": "incomplete_observation"}}
        for changes in ({"udp": 3}, {"indicated": 5}, {"dropped": 1}, {"mixed": 1}, {"known": 0},
                        {"other_context": 1}, {"size16": 2}, {"reads": 5}, {"other_dst": 1}):
            report = self.report(**{"other_context": 0, **changes})
            self.assertEqual(monitor.session_read(trial, report), "inconclusive_counters")

    def test_console_relay_reads_report_after_reserved_socket_closes(self):
        state = ("192.168.22.23", 24, 2, 98, 1024)
        with (patch.object(monitor, "os") as system, patch.object(monitor, "socket") as udp,
              patch.object(monitor.mmap, "mmap") as mapping,
              patch.object(monitor.connected_listing, "snapshot", return_value=state),
              patch.object(monitor, "wait_for_observer", return_value=120) as wait):
            system.name = "nt"
            guard = udp.socket.return_value.__enter__.return_value
            guard.getsockname.return_value = ("127.0.0.1", 53900)
            mailbox = bytearray(monitor.REPORT.size)
            mapping.return_value.__enter__.return_value = mailbox
            guard.close.side_effect = lambda: monitor.REPORT.pack_into(
                mailbox, 0, 1, 6, 6, 0, 6, 0, 0, 0, 6, 1, 0, 0, 0, 0, 0)

            def relay(sock, end):
                self.assertIs(sock, guard)
                self.assertEqual(end, 120)
                guard.close.assert_not_called()
                return {"exchange": {"to_pc": [16] * 6, "stage": "no_host_reply_observed"}}

            result = monitor.observe(None, local_probe=relay, console_relay=True)
            wait.assert_called_once_with(53900, connected_control=False, console_relay=True)
            self.assertEqual(result["session_read"], "16b_read_without_observed_reply")
            self.assertEqual(result["read16"], 6)
            self.assertNotIn(state[0], repr(result))
