import http.client
import json
import threading
import unittest
from unittest.mock import patch

from server import App, make_server, validate_config, fetch_agent, check_service
from monitor import SystemMonitor


class ConfigTests(unittest.TestCase):
    def test_examples(self):
        for name in ("dashboards.example.json", "agent.example.json"):
            with open(name) as f:
                validate_config(json.load(f))

    def test_reject_invalid(self):
        cases = [
            {"services":[{"id":"a","unit":"--help"}]},
            {"services":[{"id":"a","port":True}]},
            {"services":[{"id":"a","port":80,"path":"/\r\nX: y"}]},
            {"services":[{"id":"a","port":80,"path":"//other"}]},
            {"agents":[{"host":"node","url":"https://example.com"}]},
            {"agents":[{"host":"node","port":0}]},
            {"services":[{"id":"a","port":80},{"id":"a","port":81}]},
        ]
        for c in cases:
            with self.subTest(c=c), self.assertRaises(ValueError):
                validate_config(c)

    def test_combined_health(self):
        with patch("server.probe_unit",return_value="active"), patch("server.probe_http",return_value=(503,4.0)):
            self.assertFalse(check_service({"id":"x","unit":"x.service","port":8800},"local")["online"])

    def test_monitor(self):
        monitor=SystemMonitor()
        monitor.sample_once()
        data=monitor.get_snapshot()
        self.assertIn("cpu",data)
        self.assertNotIn("top_processes",data)
        self.assertIn("ram",data)


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.app=App({"host":"demo"},demo=True)
        self.server=make_server(self.app,0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.app.close()

    def request(self,path,method="GET",headers=None):
        conn=http.client.HTTPConnection("localhost",self.server.server_port,timeout=3)
        try:
            conn.request(method,path,headers=headers or {})
            r=conn.getresponse()
            return r.status,r.read()
        finally:
            conn.close()

    def test_demo_endpoints(self):
        with patch("server.probe_http",side_effect=AssertionError), patch("server.probe_unit",side_effect=AssertionError):
            for path in ("/","/app.js","/style.css","/api/status","/api/system","/api/changelog","/api/handoff.md"):
                self.assertEqual(self.request(path)[0],200,path)
            status=json.loads(self.request("/api/status")[1])
            self.assertTrue(status["demo"])
            self.assertEqual(status["summary"],{"total":4,"online":3,"offline":1})
            self.assertEqual(len(json.loads(self.request("/api/system")[1])["servers"]),2)
            self.assertNotIn(b"node-a",self.request("/api/handoff.md")[1])

    def test_read_only_and_host(self):
        self.assertEqual(self.request("/api/status","POST")[0],405)
        self.assertEqual(self.request("/api/status","DELETE")[0],405)
        self.assertEqual(self.request("/",headers={"Host":"example.com"})[0],403)
        self.assertEqual(self.request("/../server.py")[0],404)
        self.assertEqual(self.request("/","HEAD"),(200,b""))

    def test_agent_forward(self):
        agent=App({"host":"demo"},demo=True,agent=True)
        server=make_server(agent,0)
        th=threading.Thread(target=server.serve_forever,daemon=True)
        th.start()
        try:
            system, rows=fetch_agent({"host":"forwarded","port":server.server_port})
            self.assertIn("cpu",system)
            self.assertEqual(len(rows),2)
            self.assertTrue(all(row["host"]=="forwarded" for row in rows))
            c=http.client.HTTPConnection("localhost",server.server_port)
            c.request("GET","/")
            self.assertEqual(c.getresponse().status,404)
            c.close()
        finally:
            server.shutdown()
            server.server_close()
            th.join()
            agent.close()


if __name__ == "__main__":
    unittest.main()
