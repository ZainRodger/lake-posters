"""Publisher checks against a pretend Etsy and Printful. No network, no keys, no real posters.

    python tests/test_publish.py
"""
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.update(ETSY_API_KEY="test", ETSY_SHARED_SECRET="test", PRINTFUL_API_TOKEN="test")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
from PIL import Image  # noqa: E402

from lake_posters import etsy, lakes, listings, photos, private_host, publish as P  # noqa: E402
from lake_posters.styles import slug  # noqa: E402

REAL = json.loads(P.STATE.read_text())


class Reply:
    def __init__(self, code, body):
        self.status_code, self.body, self.ok = code, body, code < 400
        self.text, self.content = json.dumps(body), b"x"

    def json(self):
        return self.body

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(self.text, response=self)


class World:
    """Just enough of Etsy, Printful and the public file host."""

    def __init__(self):
        self.n, self.listings, self.files, self.imported, self.log = itertools.count(9_000), {}, {}, {}, []
        self.public, self.file_status, self.import_size = True, "ok", 16

    def call(self, method, url, params=None, data=None, json=None, files=None, **_):
        self.log.append((method, url, data or json))
        if method == "HEAD":
            return Reply(200 if self.public else 404, {})
        if "printful" in url:
            return self.printful(method, url.split("printful.com")[1], json)
        path = url.split("/v3/application")[-1]
        m = re.search(r"/listings/(\d+)", path)
        one = self.listings[int(m[1])] if m else None
        if method == "POST" and path.endswith("/listings"):
            i = next(self.n)
            self.listings[i] = dict(data, state="draft", images={}, inv=None)
            return Reply(200, {"listing_id": i, "title": data["title"]})
        if method == "GET" and path.endswith("/listings"):
            hits = [{"listing_id": k, "title": v["title"]} for k, v in self.listings.items()
                    if v["state"] == params["state"]]
            return Reply(200, {"count": len(hits), "results": hits})
        if path.endswith("/images"):
            if method == "GET":
                return Reply(200, {"results": [{"listing_image_id": k} for k in one["images"]]})
            i = next(self.n)
            one["images"][i] = files["image"][1]
            return Reply(200, {"listing_image_id": i})
        if "/images/" in path:
            del one["images"][int(path.split("/")[-1])]
            return Reply(200, {})
        if path.endswith("/inventory"):
            if method == "PUT":
                one["inv"] = json
                return Reply(200, {})
            return Reply(200, {"products": [{"property_values": [
                dict(v, value_ids=[abs(hash(v["values"][0])) % 999]) for v in q["property_values"]]}
                for q in one["inv"]["products"]]})
        if method == "PATCH":
            one.update(data)
            if data.get("state") == "active":
                one["files_at_activation"] = sum(f["status"] == "ok" for f in self.files.values())
            return Reply(200, {"state": one["state"], "title": one["title"], "url": "u"})
        return Reply(200, {})

    def printful(self, method, path, body):
        if path == "/v2/files":
            i = next(self.n)
            self.files[i] = {"url": body["url"], "status": self.file_status}
            return Reply(200, {"data": {"id": i, "status": "waiting"}})
        if path.startswith("/v2/files/"):
            return Reply(200, {"data": dict(self.files[int(path.split("/")[-1])], width=5400, height=7200, dpi=300)})
        if path.startswith("/sync/products/@"):
            lid = int(path.split("@")[1])
            if self.listings.get(lid, {}).get("state") != "active":
                return Reply(404, {})
            skus = [q["sku"] for q in self.listings[lid]["inv"]["products"]][:self.import_size]
            sv = self.imported.setdefault(lid, {})
            for s in skus:
                sv.setdefault(s, {"id": next(self.n), "sku": s, "file": None})
            return Reply(200, {"result": {
                "sync_product": {"id": 7, "variants": len(sv), "synced": sum(v["file"] is not None for v in sv.values())},
                "sync_variants": list(sv.values())}})
        for sv in self.imported.values():
            for v in sv.values():
                if v["id"] == int(path.split("/")[-1]):
                    v["file"] = body["files"][0]["id"]
        return Reply(200, {})


class Publish(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.saved = {(m, k): getattr(m, k) for m, k in (
            (P, "OUTPUT"), (P, "MOCKS"), (P, "STATE"), (P, "PRINT_URLS"), (P, "host_push"), (P, "host_delete"),
            (P, "PHOTO_SET"), (P, "TEXT_VERSION"), (listings, "OUTPUT"), (photos, "OUTPUT"), (photos, "PHOTOS"),
            (photos, "SIDE"), (photos, "hero"), (photos, "detail"), (photos, "sizes"), (photos, "unframed"),
            (lakes, "LISTINGS"), (requests, "request"), (etsy, "access_token"), (time, "sleep"),
            (private_host, "temp_url"), (P, "printful_mockups"))}
        self.w = World()
        out = self.dir / "output"
        P.OUTPUT = listings.OUTPUT = photos.OUTPUT = out
        P.MOCKS, photos.PHOTOS, photos.SIDE = out / "mockups", out / "photos", 120
        for name in ("hero", "detail", "sizes", "unframed"):
            setattr(photos, name, lambda lake: photos.flat(lake, photos.LEAD))
        P.STATE = lakes.LISTINGS = self.dir / "listings.json"
        P.PRINT_URLS = self.dir / "print_urls.json"
        P.STATE.write_text("{}")
        P._SNAP.clear()
        P.host_push, P.host_delete = self.push, lambda lake: None
        requests.request, etsy.access_token, time.sleep = self.w.call, lambda: "1.x", lambda s: None
        private_host.temp_url = self.temp_url
        P.printful_mockups = self.mockups

    def temp_url(self, url):
        if not self.w.public:
            raise RuntimeError(f"no temporary link for {url}: Printful can't download it without a login")
        return url

    def mockups(self, lake):
        d = P.OUTPUT / "printful_mockups"
        d.mkdir(parents=True, exist_ok=True)
        out = []
        for name in (f"{lake}_framed.jpg", f"{lake}.jpg"):
            shade = Image.open(P.poster(lake, "Classic Navy", "18x24 in")).getpixel((0, 0))  # follows the art
            Image.new("RGB", (40, 40), shade).save(d / name)
            out.append(d / name)
        return tuple(out)

    def tearDown(self):
        for (m, k), v in self.saved.items():
            setattr(m, k, v)
        shutil.rmtree(self.dir)

    def push(self, lake):
        urls = json.loads(P.PRINT_URLS.read_text()) if P.PRINT_URLS.exists() else {}
        urls[lake] = {s: f"https://host/{P.host_branch(lake)}/{slug(s)}.jpg" for s in P.STYLE_ORDER}
        P.PRINT_URLS.write_text(json.dumps(urls))

    def art(self, lake, name, state, shade=10):
        d = P.OUTPUT / lake
        d.mkdir(parents=True, exist_ok=True)
        for i, style in enumerate(P.STYLE_ORDER):
            for size, px in (("18x24", (180, 240)), ("12x16", (120, 160))):
                f = d / f"{lake}_{slug(style)}_{size}"
                Image.new("RGB", px, (shade, 40 * i, 90)).save(f"{f}.png")
                Path(f"{f}.json").write_text(json.dumps({"text": [name, state, "44 N"], "style": style, "towns": []}))
                t = time.time() + shade  # a later render is newer
                os.utime(f"{f}.png", (t, t))

    def rec(self, lake):
        return json.loads(P.STATE.read_text())[lake]

    def printed_urls(self, lake):
        lid = self.rec(lake)["listing_id"]
        return {self.w.files[v["file"]]["url"] for v in self.w.imported[lid].values()}

    # 5: a new lake must not be on sale before Printful has its files
    def test_new_lake_goes_live_in_order(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        P.go_live("burt-lake")
        lid = self.rec("burt-lake")["listing_id"]
        self.assertEqual(self.w.listings[lid]["state"], "active")
        self.assertEqual(self.w.listings[lid]["files_at_activation"], 4)
        self.assertEqual((self.rec("burt-lake")["printful_synced"], len(self.w.listings)), (16, 1))

    def test_etsy_alone_leaves_a_draft(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        P.publish_etsy("burt-lake")
        self.assertEqual([x["state"] for x in self.w.listings.values()], ["draft"])
        P.go_live("burt-lake")
        self.assertEqual([x["state"] for x in self.w.listings.values()], ["active"])

    def test_commands_on_a_new_lake_say_what_to_do(self):
        for fn in (P.printful_files, P.printful_link):
            with self.assertRaisesRegex(RuntimeError, "Run `live"):
                fn("burt-lake")

    def test_not_done_until_every_size_is_linked(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        self.w.import_size = 8
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            P.go_live("burt-lake", wait_import_s=-1)
        self.w.import_size = 16
        P.main(["link-all"])
        self.assertEqual(self.rec("burt-lake")["printful_synced"], 16)

    # 8: new art, private host, failed files
    def test_private_host_stops_before_anything_goes_on_sale(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        self.w.public = False
        with self.assertRaisesRegex(RuntimeError, "without a login"):
            P.go_live("burt-lake")
        self.assertEqual([x["state"] for x in self.w.listings.values()], ["draft"])

    def test_new_photos_are_up_before_any_old_one_goes(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        P.go_live("burt-lake")
        self.art("burt-lake", "BURT LAKE", "MICHIGAN", shade=200)
        P.PHOTO_SET += 1
        start = len(self.w.log)
        P.go_live("burt-lake")
        calls = [(m, u) for m, u, _ in self.w.log[start:] if "/images" in u and m in ("POST", "DELETE")]
        first_delete = next(i for i, (m, _) in enumerate(calls) if m == "DELETE")
        self.assertTrue(all(m == "POST" for m, _ in calls[:first_delete]))
        self.assertEqual(sum(m == "POST" for m, _ in calls), first_delete)
        rec = self.rec("burt-lake")
        self.assertEqual(rec["room_photo_source"], "printful")
        self.assertTrue(rec["framed_image_id"])

    def test_failed_file_is_sent_again(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        self.w.file_status = "failed"
        with self.assertRaisesRegex(RuntimeError, "failed"):
            P.go_live("burt-lake")
        self.w.file_status = "ok"
        P.go_live("burt-lake")
        self.assertEqual(self.rec("burt-lake")["printful_synced"], 16)

    def test_redesign_sends_new_files_and_photos_together(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        P.go_live("burt-lake")
        old, lid = self.printed_urls("burt-lake"), self.rec("burt-lake")["listing_id"]
        old_photos = set(self.w.listings[lid]["images"].values())
        self.art("burt-lake", "BURT LAKE", "MICHIGAN", shade=200)
        P.PHOTO_SET += 1
        with self.assertRaisesRegex(RuntimeError, "photos not changed"):
            P.publish_etsy("burt-lake")
        self.w.public = False  # the send fails: photos, links and the record all stay on the old art
        with self.assertRaises(RuntimeError):
            P.go_live("burt-lake")
        self.assertEqual(set(self.w.listings[lid]["images"].values()), old_photos)
        self.assertEqual((self.printed_urls("burt-lake"), self.rec("burt-lake")["printful_synced"]), (old, 16))
        self.w.public = True
        P.go_live("burt-lake")
        self.assertFalse(self.printed_urls("burt-lake") & old)
        self.assertFalse(set(self.w.listings[lid]["images"].values()) & old_photos)
        self.assertEqual(self.rec("burt-lake")["printful_synced"], 16)

    def test_a_draft_never_goes_on_sale_with_photos_and_prints_from_different_art(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        self.w.public = False
        with self.assertRaises(RuntimeError):
            P.go_live("burt-lake")
        self.w.public = True
        P.printful_files("burt-lake")  # sends the first art
        self.art("burt-lake", "BURT LAKE", "MICHIGAN", shade=200)
        P.publish_etsy("burt-lake")
        self.assertEqual([x["state"] for x in self.w.listings.values()], ["draft"])
        P.go_live("burt-lake")
        r = self.rec("burt-lake")
        self.assertEqual((r["art"], r["photo_art"], r["state"]), (P.art_id("burt-lake"),) * 2 + ("active",))
        self.assertTrue(all(P.host_branch("burt-lake") in u for u in self.printed_urls("burt-lake")))

    def test_sizes_are_not_linked_while_photos_and_prints_differ(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        P.go_live("burt-lake")
        st = json.loads(P.STATE.read_text())
        st["burt-lake"]["photo_art"] = "older"
        P.STATE.write_text(json.dumps(st))
        with self.assertRaisesRegex(RuntimeError, "different versions"):
            P.printful_link("burt-lake")

    def test_a_draft_from_a_cut_off_run_is_used_again(self):
        self.art("burt-lake", "BURT LAKE", "MICHIGAN")
        P.publish_etsy("burt-lake", activate=False)
        P.STATE.write_text("{}")  # Etsy made the draft but the run stopped before saving it
        P.go_live("burt-lake")
        self.assertEqual([x["state"] for x in self.w.listings.values()], ["active"])

    # 9: two lakes with one name
    def test_same_name_lakes_get_two_listings(self):
        P.STATE.write_text(json.dumps({"gull-lake": REAL["gull-lake"]}))
        self.assertEqual(lakes.key("Gull Lake", "MN", "relation/911711"), "gull-lake")
        mi = lakes.key("Gull Lake", "MI", "relation/1583074")
        self.assertEqual(mi, "gull-lake-mi")
        self.art(mi, "GULL LAKE", "MICHIGAN")
        P.go_live(mi)
        self.assertEqual(self.rec(mi)["lake_id"], "1583074")
        self.assertEqual(self.rec("gull-lake"), REAL["gull-lake"])
        self.assertIn("Michigan", self.w.listings[self.rec(mi)["listing_id"]]["title"])

    def test_wrong_state_art_never_touches_a_live_listing(self):
        P.STATE.write_text(json.dumps({"gull-lake": REAL["gull-lake"]}))
        self.art("gull-lake", "GULL LAKE", "MICHIGAN")
        P.TEXT_VERSION += 1
        for fn in (P.publish_etsy, P.go_live, P.refresh_text):
            with self.assertRaisesRegex(RuntimeError, "Nothing was changed"):
                fn("gull-lake")
        self.assertEqual(self.w.log, [])

    def test_the_50_live_lakes_keep_their_names_and_need_nothing(self):
        P.STATE.write_text(json.dumps(REAL))
        for k, v in REAL.items():
            self.assertEqual(P.lake_id(k), v["lake_id"])
        P.main(["link-all"])
        self.assertEqual(self.w.log, [])


if __name__ == "__main__":
    unittest.main()
