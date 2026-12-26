import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
import socket
import unittest
from unittest.mock import patch

from tools.lan_bridge import compat, framed


FRAME = b"\x00\x04" + b"\xff" * 4 + b"2getinfo xxx" + b"ab"
CONSOLE = "127.0.0.2/8"
HOST = "127.0.0.3"


class FramedTrialTests(unittest.TestCase):
    def cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = framed.main(["trial", "--ps5", CONSOLE, "--target", HOST, *args])
        self.assertEqual(code, 0)
        for secret in ("127.", "xxx", "private-reply", FRAME.hex()):
            self.assertNotIn(secret, output.getvalue())
        return json.loads(output.getvalue())

    def test_ineligible_never_binds_trial_socket(self):
        with (patch.object(framed, "read_phases", return_value=({"eligible": False}, None)),
              patch("socket.socket", side_effect=AssertionError("unexpected network operation"))):
            report = self.cli("--target-port", "28960", "--captures", *"abcde")
        self.assertEqual(report["trial"], {"stage": "ineligible", "sent": 0})

    def test_activity_in_menu_prevents_live_attempt_even_if_both_searches_repeat(self):
        samples = [(framed.PORT, FRAME)]
        with (patch("builtins.input", return_value="") as prompt,
              patch.object(framed, "listen", side_effect=[[], samples * 34, samples * 68, [], samples * 68]),
              patch("socket.socket", side_effect=AssertionError("unexpected network operation"))):
            report = self.cli("--target-port", "28960", "--guided")
        self.assertEqual(prompt.call_count, 5)
        self.assertEqual(report["issues"], ["menu_active"])
        self.assertEqual(report["trial"], {"stage": "ineligible", "sent": 0})

    def test_target_must_be_another_device_on_the_same_subnet(self):
        device = compat.lan_interface("192.168.9.4/26")
        for ip, port in (("192.168.9.4", 28960), ("192.168.9.0", 28960), ("192.168.9.63", 28960),
                         ("192.168.9.68", 28960), ("8.8.8.8", 28960), ("127.0.0.1", 28960),
                         ("192.168.9.7", 22), ("192.168.9.7", framed.PORT), ("192.168.9.7", 65536)):
            with self.subTest(ip=ip, port=port), self.assertRaises(ValueError):
                framed.target_endpoint(device, ip, port)
        self.assertEqual(framed.target_endpoint(device, "192.168.9.7", 28960), ("192.168.9.7", 28960))

    def test_no_replay_after_passive_observations(self):
        match = (framed.PORT, FRAME)
        for fresh in ([], [(1, FRAME)], [(framed.PORT, FRAME + b"x")],
                      [(framed.PORT, FRAME[:-1] + b"z"), match]):
            with (self.subTest(fresh=fresh), patch("builtins.input", return_value=""),
                  patch.object(framed, "listen", side_effect=[[], [], [match]*2, [], [match]*2, fresh]),
                  patch("socket.socket", side_effect=AssertionError("unexpected transmission"))):
                report = self.cli("--target-port", "28960", "--guided")
                self.assertTrue(report["eligible"])
                self.assertEqual(report["trial"]["sent"], 0)
                self.assertEqual(report["trial"]["stage"], "unexpected_live_packet" if fresh else "no_live_packet")

    def test_receive_timeout_and_os_error_are_distinct(self):
        for error, stage in ((socket.timeout(), "no_reply"), (ConnectionRefusedError(), "receive_error")):
            with (self.subTest(stage=stage), patch("socket.socket") as sock, contextlib.redirect_stderr(io.StringIO()),
                  patch.object(framed, "listen", return_value=[(framed.PORT, FRAME)])):
                upstream = sock.return_value.__enter__.return_value
                upstream.recv.side_effect = error
                result = framed.trial(compat.lan_interface(CONSOLE), FRAME, (HOST, 28960))
                upstream.send.assert_called_once_with(FRAME)
                self.assertEqual(result, {"stage": stage, "sent": 1})

    def udp(self, ip):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(sock.close)
        sock.settimeout(2)
        sock.bind((ip, 0))
        return sock

    def test_loopback_only_one_new_request_and_no_reply_to_console(self):
        console = self.udp("127.0.0.2")
        host = self.udp(HOST)
        foreign = self.udp("127.0.0.4")
        port = console.getsockname()[1]
        receiver = ("127.0.0.1", port)
        reply = b"\xff\xff\xff\xffinfoResponse\nprivate-reply"
        match = (port, FRAME)
        real_listen = framed.listen

        def traffic(_seconds):
            foreign.sendto(b"unrelated", receiver)
            console.sendto(FRAME, receiver)
            console.sendto(FRAME, receiver)

        def answer():
            data, source = host.recvfrom(1024)
            host.sendto(reply, source)
            return data

        phases = iter([[], [], [match]*2, [], [match]*2])

        def listen(device, seconds):
            return next(phases, real_listen(device, 2))

        with (ThreadPoolExecutor(max_workers=1) as pool, patch.object(framed, "PORT", port),
              patch.object(framed, "listen", side_effect=listen),
              patch("builtins.input", return_value="") as prompt,
              patch.object(framed, "announce", side_effect=traffic)):
            observed = pool.submit(answer)
            report = self.cli("--target-port", str(host.getsockname()[1]), "--guided")
            self.assertTrue(report["eligible"])
            self.assertFalse(report["compatibility_established"])
            self.assertEqual(prompt.call_count, 6)
            self.assertEqual(observed.result(), FRAME)
        self.assertEqual(report["trial"], {"stage": "udp_reply", "sent": 1, "reply_bytes": len(reply),
                                          "info_response": True})
        for sock in (host, console):
            sock.settimeout(0.1)
            with self.assertRaises(socket.timeout):
                sock.recvfrom(1024)


if __name__ == "__main__":
    unittest.main()
