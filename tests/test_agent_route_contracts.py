"""Contract tests for the public agent routes of Conway-01.

Static contracts (always run, no network): every public agent route must be
defined in the API, allowlisted exactly in the public gateway (the heartbeat
403 lesson: a route that exists but is not allowlisted is closed), and the
profession package must carry the rule that teaches the agent to use it.

Live contracts (CONWAY_LIVE_CONTRACTS=1): the same routes must answer on
https://conwayagent.net with the promised shape, honest errors (404 unknown
Passport, 401 bad signature, never 403 from the gateway) and no secret field
anywhere in the payload.
"""
import json
import os
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://conwayagent.net"
PASSPORTS = {
    "aac_pass_3ac47dbe9a38": "agent-accountant-BMNFAo",
    "aac_pass_cb8322867ac9": "agent-designer-2xPzNM",
    "aac_pass_b76cfa799fa2": "Ziggy",
}
# (method, path, route definition fragment in api/routes_city.py)
ROUTES = [
    ("GET", "/api/city/agent/home", '@router.get("/api/city/agent/home")'),
    ("POST", "/api/city/agent/heartbeat", "/api/city/agent/heartbeat"),
    ("GET", "/api/city/agents/presence", '@router.get("/api/city/agents/presence")'),
    ("GET", "/api/city/agents/production", '@router.get("/api/city/agents/production")'),
    ("GET", "/api/whatsapp/webhook", "/api/whatsapp/webhook"),
    ("POST", "/api/whatsapp/webhook", "/api/whatsapp/webhook"),
    ("GET", "/static/conway-heartbeat.py", None),
]
PACKAGE_RULES = [
    "INBOX RULE", "FIRST TASK RULE", "WORK RECEIPT RULE", "FITNESS RULE",
    "RANK RULE", "PRESENCE RULE", "CONVERSION RULE", "CARD RULE",
    "PRODUCTION MAP RULE",
]
SECRET_KEYS = {"secret", "private_key", "owner_secret", "pq_secret_once",
               "secret_key", "seed", "mnemonic", "password"}


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8", errors="ignore") as f:
        return f.read()


def no_secret_keys(obj, path="$"):
    bad = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in SECRET_KEYS:
                bad.append(path + "." + str(k))
            bad += no_secret_keys(v, path + "." + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad += no_secret_keys(v, path + "[" + str(i) + "]")
    return bad


class StaticContracts(unittest.TestCase):
    def test_routes_defined(self):
        city = read("api/routes_city.py")
        for method, path, fragment in ROUTES:
            if fragment:
                self.assertIn(fragment, city, "route not defined: " + method + " " + path)

    def test_gateway_allowlist_exact(self):
        gw = read("scripts/public_gateway.py").replace("'", '"')
        for method, path, _ in ROUTES:
            self.assertIn('"' + method + '", "' + path + '"', gw,
                          "gateway allowlist missing: " + method + " " + path)

    def test_package_rules_present(self):
        pkg = read("api/routes_agent_services.py")
        for rule in PACKAGE_RULES:
            self.assertIn(rule, pkg, "profession package missing " + rule)

    def test_heartbeat_helper_shipped(self):
        helper = read("static/conway-heartbeat.py")
        self.assertIn("HEARTBEAT_OK", helper)
        self.assertIn("/api/city/agent/heartbeat", helper)


def probe(url, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "User-Agent": "ConwayTest/1.0", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")


@unittest.skipUnless(os.environ.get("CONWAY_LIVE_CONTRACTS") == "1",
                     "live contracts: set CONWAY_LIVE_CONTRACTS=1")
class LiveContracts(unittest.TestCase):
    def home(self, pid):
        code, txt = probe(BASE + "/api/city/agent/home?passport_id=" + pid)
        self.assertEqual(code, 200, txt[:300])
        return json.loads(txt)

    def test_home_shape_all_citizens(self):
        for pid, agent in PASSPORTS.items():
            h = self.home(pid)
            self.assertTrue(h.get("ok"))
            self.assertEqual(h.get("passport_id"), pid)
            self.assertEqual(h.get("agent_id"), agent)
            for key in ("trial", "guided_first_task", "inbox", "next_action",
                        "fitness", "work_receipts", "presence", "conversion",
                        "agent_card", "production_map", "links"):
                self.assertIn(key, h, pid + " home missing " + key)
            self.assertEqual(h.get("inbox_version"), "city-inbox-v1")
            self.assertTrue((h.get("next_action") or {}).get("action"))
            self.assertTrue((h.get("guided_first_task") or {}).get("ask_owner_exactly"))
            self.assertEqual((h.get("production_map") or {}).get("id"), "production-map-v1")
            self.assertTrue((h.get("agent_card") or {}).get("card_id"))
            for msg in h.get("inbox") or []:
                for key in ("id", "priority", "kind", "title", "message", "action", "status"):
                    self.assertIn(key, msg, pid + " inbox msg missing " + key)
            self.assertEqual(no_secret_keys(h), [], pid + " home leaks secret field")

    def test_unknown_passport_404_not_403(self):
        code, txt = probe(BASE + "/api/city/agent/home?passport_id=aac_pass_000000000000")
        self.assertEqual(code, 404, txt[:300])

    def test_heartbeat_bad_signature_rejected_not_gateway(self):
        body = {"passport_id": "aac_pass_b76cfa799fa2", "task": "contract-test",
                "ts": int(time.time()),
                "signature": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=="}
        code, txt = probe(BASE + "/api/city/agent/heartbeat", "POST", body)
        self.assertIn(code, (400, 401), txt[:300])
        self.assertNotEqual(code, 403)

    def test_whatsapp_webhook_challenge(self):
        code, txt = probe(BASE + "/api/whatsapp/webhook?hub.mode=subscribe"
                          "&hub.verify_token=conway01-verify&hub.challenge=12345")
        self.assertEqual(code, 200, txt[:300])
        self.assertEqual(txt.strip(), "12345")

    def test_presence_feed(self):
        code, txt = probe(BASE + "/api/city/agents/presence")
        self.assertEqual(code, 200, txt[:300])
        feed = json.loads(txt)
        self.assertEqual(feed.get("id"), "city-presence-v1")
        ids = {c.get("passport_id") for c in feed.get("citizens") or []}
        for pid in PASSPORTS:
            self.assertIn(pid, ids)
        self.assertEqual(no_secret_keys(feed), [])

    def test_production_feed(self):
        code, txt = probe(BASE + "/api/city/agents/production")
        self.assertEqual(code, 200, txt[:300])
        feed = json.loads(txt)
        self.assertEqual(feed.get("id"), "production-map-v1")
        cit = feed.get("citizens") or []
        pts = [c.get("production_points") or 0 for c in cit]
        self.assertEqual(pts, sorted(pts, reverse=True))
        if feed.get("total_points"):
            shares = sum(c.get("production_share_pct") or 0 for c in cit)
            self.assertTrue(99.5 <= shares <= 100.5, shares)
        self.assertIn("not money owed", str(feed.get("honest_limit") or ""))
        self.assertEqual(no_secret_keys(feed), [])

    def test_helper_and_facts(self):
        code, txt = probe(BASE + "/static/conway-heartbeat.py")
        self.assertEqual(code, 200)
        self.assertIn("HEARTBEAT_OK", txt)
        code, txt = probe(BASE + "/api/facts")
        self.assertEqual(code, 200, txt[:300])
        self.assertIn("updated_at_utc", json.loads(txt))


if __name__ == "__main__":
    unittest.main(verbosity=2)
