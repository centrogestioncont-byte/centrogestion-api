# -*- coding: utf-8 -*-
"""ARREGLO 291: dos aparatos registrando a la vez no se pisan los saldos.

Servidor de verdad (HTTP) con una Mongo de mentira, y dos aparatos que
parten de la misma foto. Antes: 1.000, +100 y +200 -> 1.200.

A mano:  python3 pruebas/saldos.py
"""
import sys, os, types, json, threading, urllib.request, urllib.error, time
from datetime import datetime, timedelta, timezone

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

f = types.ModuleType("pymongo"); f.ASCENDING = 1; f.MongoClient = object
class _RO(object):
    def __init__(self, filtro, doc, upsert=False):
        self.filtro, self.doc = filtro, doc
f.ReplaceOne = _RO
e = types.ModuleType("pymongo.errors"); e.PyMongoError = Exception; f.errors = e
sys.modules["pymongo"] = f; sys.modules["pymongo.errors"] = e
fb = types.ModuleType("bson"); fb.ObjectId = str
eb = types.ModuleType("bson.errors"); eb.InvalidId = Exception; fb.errors = eb
sys.modules["bson"] = fb; sys.modules["bson.errors"] = eb

import main
main.Manejador.log_message = lambda *a, **k: None

class Col(object):
    def __init__(s, docs=None): s.docs = list(docs or [])
    def find_one(s, q=None):
        for d in s.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()): return dict(d)
        return None
    def find(s, q=None, proy=None): return list(dict(d) for d in s.docs)
    def update_one(s, q, upd, upsert=False):
        for d in s.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                d.update(upd.get("$set") or {}); return
        if upsert: s.docs.append(dict(q, **(upd.get("$set") or {})))
    def insert_one(s, d): s.docs.append(dict(d))
    def delete_one(s, q): pass
    def delete_many(s, q): pass
    def create_index(s, *a, **k): pass
    def bulk_write(s, ops, ordered=True):
        for op in ops:
            k = op.filtro.get("_id")
            s.docs = [d for d in s.docs if d.get("_id") != k]
            s.docs.append(dict(op.doc))
    def count_documents(s, q=None): return len(s.docs)

VENCE = datetime.now(timezone.utc) + timedelta(days=7)
class Base(object):
    def __init__(s):
        s.c = {
            "usuarios": Col([
                {"_id": "u-ad", "correo": "ella@x.com", "nombre": "Ella",
                 "rol": "admin", "activo": True, "permisos": {"editar": True}},
                {"_id": "u-op", "correo": "ope@x.com", "nombre": "Operador",
                 "rol": "brl", "activo": True, "permisos": {"editar": True}},
                {"_id": "u-op2", "correo": "ope2@x.com", "nombre": "Con egresos",
                 "rol": "brl", "activo": True,
                 "permisos": {"editar": True, "egresos": True}},
            ]),
            "sesiones": Col([
                {"_id": "T-AD", "usuarioId": "u-ad", "vence": VENCE},
                {"_id": "T-OP", "usuarioId": "u-op", "vence": VENCE},
                {"_id": "T-OP2", "usuarioId": "u-op2", "vence": VENCE},
            ]),
            "estado": Col([
                {"_id": "prestamos", "v": [{"id": 9, "monto": 100, "cliente": "SUYO"}]},
                {"_id": "egresos", "v": [{"id": 8, "motivo": "LUZ", "monto": 50}]},
                {"_id": "config", "v": {"pct_sueldo": 30, "aperturaUsdt": 2544.79}},
                {"_id": "cuentas", "v": [{"id": "c1", "nombre": "BDV", "saldo": 1000}]},
                {"_id": "brl", "v": []},
                {"_id": "__meta", "ts": 1000},
            ]),
            "auditoria": Col(), "respaldos": Col(),
        }
    def __getitem__(s, n): return s.c.setdefault(n, Col())
    def __getattr__(s, n): return s.c.setdefault(n, Col())
    def list_collection_names(s): return list(s.c)

BASE = Base()
main.obtener_base = lambda: BASE
main.ORIGENES_OK = ["*"]

# Puerto 0: lo elige el sistema. Uno fijo choca con lo que haya levantado
# y la prueba fallaria por una razon que no tiene nada que ver.
srv = main.ThreadingHTTPServer(("127.0.0.1", 0), main.Manejador)
PUERTO = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
time.sleep(0.4)

def put(testigo, estado, ts=2000, movs=None):
    req = urllib.request.Request(
        "http://127.0.0.1:%d/estado" % PUERTO,
        data=json.dumps({"estado": estado, "_ts": ts, "_proto": 2, "_movs": movs or []}).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + testigo},
        method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as ex:
        return ex.code, json.loads(ex.read().decode())

def get(testigo):
    req = urllib.request.Request("http://127.0.0.1:%d/estado" % PUERTO,
                                 headers={"Authorization": "Bearer " + testigo})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())

fallos = []
def ok(c, m, x=""):
    print(("  ok   " if c else "  FALLA ") + m + ("" if c else "  -> " + str(x)))
    if not c: fallos.append(m)

import copy
def lote(i, **k):
    return dict({"id": i, "tipo": "venta", "moneda": "VES", "cuentaDestinoId": "ve",
                 "fechaIso": "2026-12-2%d" % i, "bs": 1000, "restante": 0}, **k)
def poner(**k):
    base = {"cuentas": [{"id": "cn", "nombre": "CNPJ", "saldo": 1000, "_mod": 1}],
            "brl": [], "inventarioUsdt": [], "inventarioUsdt_cerrado": []}
    base.update(k)
    BASE.c["estado"] = Col([{"_id": a, "v": copy.deepcopy(b)} for a, b in base.items()]
                           + [{"_id": "_meta", "ts": 1000}])
def foto():
    return get("T-AD")["estado"]
def saldo(e, i="cn"):
    return [c for c in e["cuentas"] if c["id"] == i][0]["saldo"]
def lotes(e, lista="inventarioUsdt", campo="bsRestante"):
    return {l["id"]: l.get(campo) for l in e[lista]}
HORA = int(time.time() * 1000)
def b36(n):
    s = ""
    while n: n, r = divmod(n, 36); s = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + s
    return s
N = [0]
def mov(**k):
    N[0] += 1
    b = k.pop("b", None)
    m = {"i": "%s-%d" % (b36(HORA + N[0]), N[0]), "k": {c.replace("__", ":"): v for c, v in k.items()}}
    if b: m["b"] = b
    return m
def registrar(e, uid, mod, m):
    """Un aparato: su foto, su remesa y su cuenta movida, como manda la app."""
    e = copy.deepcopy(e)
    e["brl"].append({"_uid": uid, "d": "22/12/26", "cl": uid, "_mod": mod})
    c = e["cuentas"][0]; c["saldo"] = c["saldo"] + m["k"].get("c:cn:saldo", 0); c["_mod"] = mod
    for l in e["inventarioUsdt"]:
        l["bsRestante"] = l["bsRestante"] + m["k"].get("l:%s:bsRestante" % l["id"], 0); l["_mod"] = mod
    return put("T-AD", e, ts=mod, movs=[m])

print("== Dos aparatos a la vez, misma cuenta y mismo lote ==")
poner(inventarioUsdt=[lote(1, bs=100000, bsRestante=100000)])
f = foto()
a = mov(c__cn__saldo=100, l__1__bsRestante=-17500)
b = mov(c__cn__saldo=200, l__1__bsRestante=-35000)
registrar(f, "ELLA", 20, a)
cod, d = registrar(f, "ESPOSO", 10, b)
e = foto()
ok(saldo(e) == 1300, "el saldo suma los dos: 1.300", saldo(e))
ok(lotes(e) == {1: 47500}, "y el lote baja los dos: 47.500", lotes(e))
ok(len(e["brl"]) == 2, "con las dos remesas")
ok(saldo(d["estado"]) == 1300, "y eso es lo que se le contesta al aparato")
ok(b["i"] in d["_movsVistos"], "diciendole que movimientos ya estan sumados")
ok("_movsVistos" not in e, "sin meterlos entre sus datos")

print("\n== Se corta el internet y el envio se repite ==")
registrar(f, "ESPOSO", 10, b); registrar(f, "ESPOSO", 10, b)
ok(saldo(foto()) == 1300, "no se suma dos veces", saldo(foto()))

print("\n== Borrar la misma remesa en los dos ==")
marca = {"brl": [{"id": "ELLA", "ts": HORA}]}
for _ in range(2):
    e = foto(); e["_deletedMerge"] = marca
    put("T-AD", e, movs=[mov(c__cn__saldo=-100, b=[["brl", "ELLA"]])])
ok(saldo(foto()) == 1200, "el dinero sale una vez", saldo(foto()))

print("\n== Los dos gastan el final del mismo lote ==")
poner(inventarioUsdt=[lote(1, bsRestante=100), lote(2, bsRestante=1000),
                      lote(3, bsRestante=1000, cuentaDestinoId="otro")])
f = foto()
registrar(f, "A", 10, mov(l__1__bsRestante=-100))
registrar(f, "B", 20, mov(l__1__bsRestante=-30))
ok(lotes(foto()) == {1: 0, 2: 970, 3: 1000},
   "lo que falta sale del siguiente de la misma cuenta, nada en negativo", lotes(foto()))

print("\n== Uno lo vacio y archivo; el otro le devuelve lo suyo ==")
poner(inventarioUsdt_cerrado=[lote(1, bsRestante=0, _cerrado=True)],
      _deletedMerge={"inventarioUsdt": [{"id": 1, "ts": HORA}]})
put("T-AD", foto(), movs=[mov(l__1__bsRestante=30)])
e = foto()
ok(lotes(e) == {1: 30} and lotes(e, "inventarioUsdt_cerrado") == {},
   "vuelve a la lista viva, donde se puede gastar", (e["inventarioUsdt"], e["inventarioUsdt_cerrado"]))
put("T-AD", e, movs=[]); ok(lotes(foto()) == {1: 30}, "y sigue ahi en el guardado siguiente")

print("\n== Una cuenta y un lote nuevos entran con lo que traen ==")
poner(); e = foto()
e["cuentas"].append({"id": "nv", "nombre": "NUEVA", "saldo": 55})
e["inventarioUsdt"].append(lote(5, bsRestante=400))
put("T-AD", e, movs=[mov(c__nv__saldo=5, l__5__bsRestante=-600)])
ok(saldo(foto(), "nv") == 55 and lotes(foto()) == {5: 400}, "sin sumarles nada encima")

print("\n== Una app vieja no puede pisar a nadie ==")
req = urllib.request.Request("http://127.0.0.1:%d/estado" % PUERTO,
    data=json.dumps({"estado": {"cuentas": [{"id": "cn", "saldo": 1, "_mod": 9e12}]}, "_ts": 9e12}).encode(),
    headers={"Content-Type": "application/json", "Authorization": "Bearer T-AD"}, method="PUT")
with urllib.request.urlopen(req, timeout=10) as r:
    cod, d = r.status, json.loads(r.read().decode())
ok(saldo(foto()) == 1000, "no se guarda", saldo(foto()))
ok(cod == 202 and d["clavesRechazadas"] and "desactualizada" in d["error"], "y se le dice", (cod, d.get("error")))

print("\n== La memoria de movimientos llena ==")
BASE.c["estado"].docs.append({"_id": "_movsVistos", "v": [b36(HORA + i) + "-x%d" % i for i in range(main.MOVS_GUARDADOS)]})
put("T-AD", foto(), movs=[{"i": b36(HORA - 999999) + "-viejo", "k": {"c:cn:saldo": 500}}])
ok(saldo(foto()) == 1000, "algo mas viejo que lo que recuerda no se suma a ciegas", saldo(foto()))
ok(len([x for x in BASE.c["estado"].docs if x["_id"] == "_movsVistos"][0]["v"]) == main.MOVS_GUARDADOS,
   "y la memoria no crece")

srv.shutdown()
print("\n" + ("FALLARON %d" % len(fallos) if fallos else "Todo en orden."))
sys.exit(1 if fallos else 0)
