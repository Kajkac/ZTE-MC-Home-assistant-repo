"""Offline regression tests for session serialization and cookie forwarding."""
import ast
import concurrent.futures
import pathlib
import threading
import time
import types
import unittest
from http.cookies import SimpleCookie
from unittest.mock import patch
import importlib.util
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = "test_zte_lan_session"
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = []
sys.modules[PACKAGE] = pkg
for module in ("mc", "const", "g5_ultra_client"):
    stub = types.ModuleType(PACKAGE + "." + module)
    sys.modules[stub.__name__] = stub
    setattr(pkg, module, stub)
pkg.const.ROUTER_TYPE_G5_ULTRA = "ultra"
pkg.g5_ultra_client.G5UltraRouterRunner = object
spec = importlib.util.spec_from_file_location(
    PACKAGE + ".router_backend", ROOT / "custom_components/zte_router/router_backend.py"
)
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)

ROOT = pathlib.Path(__file__).resolve().parents[1]
tree = ast.parse((ROOT / "custom_components/zte_router/mc.py").read_text())
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "zteRouter")
method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "request_with_session")
isolated = ast.Module(body=[method], type_ignores=[])

class SessionTests(unittest.TestCase):
    def test_same_router_polling_serializes(self):
        gate = threading.Barrier(2)
        counter = threading.Lock()
        active = 0
        high_water = 0
        def fake(*args):
            nonlocal active, high_water
            with counter:
                active += 1
                high_water = max(high_water, active)
            time.sleep(.04)
            with counter:
                active -= 1
            return "OK"
        def poll(command):
            gate.wait(timeout=2)
            return backend.run_router_commands("MC","192.0.2.1","dummy","user",command)
        with patch.object(backend,"_run_mc_commands",side_effect=fake):
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                self.assertEqual(list(pool.map(poll,["3,7,16","6"])),["OK","OK"])
        self.assertEqual(high_water,1)

    def test_other_routers_keep_independent_locks(self):
        self.assertIsNot(backend._get_mc_lock("192.0.2.1"),backend._get_mc_lock("192.0.2.2"))

    def send(self,cookies,stok):
        captured = {}
        def request(method,url,headers,body):
            captured.update(headers)
            return types.SimpleNamespace(status=200,data=b'{"lan_station_list":[]}')
        ns={"SimpleCookie":SimpleCookie,"time":time,"s":types.SimpleNamespace(request=request)}
        exec(compile(isolated,"mc.py","exec"),ns)
        router=types.SimpleNamespace(cookies=cookies,stok=stok)
        headers={"Referer":"http://192.0.2.1/"}
        ns["request_with_session"](router,"GET","http://192.0.2.1/test",headers)
        self.assertNotIn("Cookie",headers)
        return captured.get("Cookie")

    def test_cookie_only_firmware(self):
        self.assertEqual(self.send({"session":"example","auth":"sample"},None),"session=example; auth=sample")

    def test_stok_plus_other_cookie(self):
        self.assertEqual(self.send({"stok":"sample","session":"example"},"sample"),"stok=sample; session=example")

    def test_legacy_stok(self):
        self.assertEqual(self.send({},"sample"),"stok=sample")

    def test_no_session_cookie(self):
        self.assertIsNone(self.send({},None))

if __name__=="__main__":
    unittest.main()
