#!/usr/bin/env python3
"""Unit tests for the collector rules. Run:  python3 collector/tests.py"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import korean  # noqa: E402
import normalize as N  # noqa: E402
from classify import classify  # noqa: E402


class PriceTests(unittest.TestCase):
    def test_title_for_price(self):
        m = N.parse_money("Klein Tools KNECT 16-in-1 Screwdriver for $20 + free shipping w/ Prime")
        self.assertEqual(m["price"], 20.0)

    def test_marked_down_from(self):
        m = N.parse_money("Target has it marked down to $86.32 from $269.74, a $183.42 cut off list.")
        self.assertEqual(m["price"], 86.32)
        self.assertEqual(m["list_price"], 269.74)
        self.assertEqual(m["discount_pct"], 68)

    def test_list_price_phrase(self):
        m = N.parse_money("a $161 drop from the $448 list price")
        self.assertIsNone(m["price"]) if m["price"] is None else None
        self.assertEqual(m["list_price"], 448.0)

    def test_amount_off_is_not_a_price(self):
        m = N.parse_money("Extra 25% off + $50 off $200 + free shipping")
        self.assertIsNone(m["price"])

    def test_range_is_not_a_price(self):
        m = N.parse_money("Cyber Week TV Deals at Best Buy for From $70 to $100")
        self.assertTrue(m["range"])
        self.assertIsNone(m["price"])

    def test_save_amount_is_not_a_price(self):
        m = N.parse_money("Save $30 on the usual price with this code")
        self.assertIsNone(m["price"])


class CodeTests(unittest.TestCase):
    def test_quoted_promo_code(self):
        self.assertEqual(
            N.extract_code('At eBay, use promo code "VIPNOVTAKE8" to get this LEGO for $40.'), "VIPNOVTAKE8"
        )

    def test_code_after_with(self):
        self.assertEqual(N.extract_code("extra 25% off with code CYBER50 at checkout"), "CYBER50")

    def test_no_code(self):
        self.assertIsNone(N.extract_code("no code here at all, just $20 off"))

    def test_brand_is_not_a_code(self):
        self.assertIsNone(N.extract_code("Get this at Amazon for $20, the best price we found."))


class CouponTests(unittest.TestCase):
    def test_clip_coupon(self):
        self.assertIsNotNone(N.extract_coupon("Clip the 20% coupon on the product page"))

    def test_none(self):
        self.assertIsNone(N.extract_coupon("Nothing about coupons here"))


class AmazonLinkTests(unittest.TestCase):
    def test_existing_tag_is_replaced(self):
        url = N.merge_amazon_tag("https://www.amazon.com/dp/B0D1XD1ZV3?tag=other-20&th=1", "ssagaesa-20")
        self.assertEqual(url, "https://www.amazon.com/dp/B0D1XD1ZV3?tag=ssagaesa-20")

    def test_gp_product_is_normalised_to_dp(self):
        url = N.merge_amazon_tag("https://www.amazon.com/gp/product/B01N5IB20Q/ref=abc", "ssagaesa-20")
        self.assertEqual(url, "https://www.amazon.com/dp/B01N5IB20Q?tag=ssagaesa-20")

    def test_placeholder_tag_is_dropped(self):
        url = N.merge_amazon_tag("https://www.amazon.com/dp/B0D1XD1ZV3?tag=other-20", "YOUR_TAG-20")
        self.assertEqual(url, "https://www.amazon.com/dp/B0D1XD1ZV3")

    def test_non_amazon_untouched(self):
        url = N.merge_amazon_tag("https://www.target.com/p/-/A-123", "ssagaesa-20")
        self.assertEqual(url, "https://www.target.com/p/-/A-123")

    def test_asin(self):
        self.assertEqual(N.extract_asin("https://www.amazon.com/gp/aw/d/B0ABCDEF12?x=1"), "B0ABCDEF12")


class TitleTests(unittest.TestCase):
    def test_price_and_shipping_tail_removed(self):
        self.assertEqual(
            N.clean_title('Pinmoco 70" Fireplace TV Stand for $287 + free shipping'),
            'Pinmoco 70" Fireplace TV Stand',
        )

    def test_lowercase_title_is_title_cased(self):
        self.assertEqual(
            N.clean_title("star wars outlaws xbox series x BJ's wholesale $4.99"),
            "Star Wars Outlaws Xbox Series X BJ's Wholesale",
        )

    def test_leading_price_and_store_are_stripped(self):
        self.assertEqual(
            N.clean_title("$19.99: Mafia: The Old Country - Xbox Series X at Amazon"),
            "Mafia: The Old Country - Xbox Series X",
        )
        self.assertEqual(
            N.clean_title("$39, Amz, CRAFTSMAN V20 Lithium Ion Battery, 4.0-Amp Hour"),
            "CRAFTSMAN V20 Lithium Ion Battery, 4.0-Amp Hour",
        )
        self.assertEqual(
            N.clean_title("$24.99* | Final Fantasy VII: Rebirth (Nintendo Switch 2) $24.99 + Free S/H"),
            "Final Fantasy VII: Rebirth (Nintendo Switch 2)",
        )


class CategoryTests(unittest.TestCase):
    def test_brand_wins(self):
        self.assertEqual(classify("Milwaukee M12 12-Volt Lithium-Ion Battery Pack", "Power Tools"),
                         "Tools & Auto")

    def test_pets(self):
        self.assertEqual(classify("Furbo 360 dog camera with treat tossing"), "Pets")

    def test_fashion(self):
        self.assertEqual(classify("Ecotech Veer 24 Hardside Spinner Checked Luggage"), "Fashion")

    def test_unknown(self):
        self.assertEqual(classify("Random thing"), "Other")


class KoreanCopyTests(unittest.TestCase):
    def test_summary_with_discount_and_shipping(self):
        deal = {"price": 86.32, "list_price": 269.74, "discount_pct": 68, "retailer": "Target",
                "free_shipping": True}
        text = korean.summary_ko(deal)
        self.assertIn("68%", text)
        self.assertIn("$86.32", text)
        self.assertIn("무료배송", text)
        self.assertIn("타깃", text)

    def test_threads_post_has_link_and_hashtags(self):
        deal = {"price": 20, "list_price": None, "discount_pct": None, "retailer": "Amazon",
                "title": "Klein Tools Screwdriver", "slug": "klein-tools-screwdriver-75f8",
                "promo_code": None, "free_shipping": False}
        post = korean.threads_post(deal, "싸게사", "ssagaesa.com")
        self.assertIn("ssagaesa.com/d/klein-tools-screwdriver-75f8", post)
        self.assertIn("#아마존핫딜", post)
        self.assertIn("$20", post)


class AmazonOnlyTests(unittest.TestCase):
    """The site must show Amazon deals and nothing else."""

    CONFIG = {"collector": {"amazon_only": True, "max_items": 120, "retention_days": 7},
              "affiliate_tag": "YOUR_TAG-20", "amazon_assoc_tag": "", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    def _raw(self, retailer, link, title="Anker 621 MagGo Battery Pack for $29.99"):
        return {"source": "dealnews", "title": title, "link": link, "retailer": retailer,
                "description": f"At {retailer}, get this Anker 621 MagGo Battery Pack for $29.99.",
                "published": "Tue, 01 Dec 2026 09:00:00 GMT"}

    def test_other_stores_are_filtered_out(self):
        stores = [
            ("Walmart", "https://www.walmart.com/ip/anker-621/12345"),
            ("eBay", "https://www.ebay.com/itm/123456"),
            ("Best Buy", "https://www.bestbuy.com/site/anker-621/6500001.p"),
            ("Target", "https://www.target.com/p/anker-621/-/A-86000001"),
            ("Lowe's", "https://www.lowes.com/pd/anker-621/5000001"),
            ("Woot (An Amazon Company)", "https://sellout.woot.com/offers/anker-621"),
        ]
        for retailer, link in stores:
            with self.subTest(retailer=retailer):
                self.assertFalse(N.is_amazon_item(self._raw(retailer, link)))
                self.assertIsNone(N.build_deal(self._raw(retailer, link), self.CONFIG))

    def test_amazon_store_is_kept(self):
        raw = self._raw("Amazon", "https://www.dealnews.com/Anker-621/22455034.html")
        self.assertTrue(N.is_amazon_item(raw))
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["retailer"], "Amazon")

    def test_amazon_link_without_retailer_is_kept(self):
        raw = self._raw("", "https://www.amazon.com/dp/B0D1XD1ZV3")
        self.assertTrue(N.is_amazon_item(raw))
        self.assertIsNotNone(N.build_deal(raw, self.CONFIG))

    def test_asin_alone_is_enough(self):
        raw = self._raw("", "https://slickdeals.net/f/12345")
        raw["asin"] = "B009LQD2CC"
        self.assertTrue(N.is_amazon_item(raw))

    def test_archived_non_amazon_deals_are_purged(self):
        deals = [
            {"id": "1", "retailer": "Amazon", "buy_url": "https://www.amazon.com/s?k=x"},
            {"id": "2", "retailer": "Walmart", "buy_url": "https://www.walmart.com/ip/1"},
            {"id": "3", "retailer": "eBay", "buy_url": "https://www.ebay.com/itm/2"},
            {"id": "4", "retailer": "Best Buy", "buy_url": "https://www.bestbuy.com/site/3"},
            {"id": "5", "retailer": "Amazon", "asin": "B0D1XD1ZV3",
             "buy_url": "https://www.amazon.com/dp/B0D1XD1ZV3"},
        ]
        kept, dropped = N.filter_amazon_deals(deals)
        self.assertEqual([d["id"] for d in kept], ["1", "5"])
        self.assertEqual(dropped, 3)

    def test_direct_listing_link_when_asin_known(self):
        raw = self._raw("Amazon", "https://www.dealnews.com/Anker-621/22455034.html")
        raw["asin"] = "B0D1XD1ZV3"
        raw["merchant_url"] = "https://www.amazon.com/dp/B0D1XD1ZV3?tag=dealnewscom"
        deal = N.build_deal(raw, self.CONFIG)
        self.assertEqual(deal["asin"], "B0D1XD1ZV3")
        self.assertEqual(deal["buy_kind"], "asin")
        self.assertEqual(deal["buy_url"], "https://www.amazon.com/dp/B0D1XD1ZV3")

    def test_search_link_when_asin_unknown(self):
        raw = self._raw("Amazon", "https://www.dealnews.com/Anker-621/22455034.html")
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNone(deal["asin"])
        self.assertEqual(deal["buy_kind"], "search")
        self.assertTrue(deal["buy_url"].startswith("https://www.amazon.com/s?k="))

    def test_gate_can_be_switched_off_in_config(self):
        config = {"collector": {"amazon_only": False}, "categories": ["Tech"]}
        raw = self._raw("Walmart", "https://www.walmart.com/ip/anker-621/12345")
        self.assertIsNotNone(N.build_deal(raw, config))


class SourceParsingTests(unittest.TestCase):
    RSS = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:dealnews=\"https://www.dealnews.com/rss\" xmlns:media=\"http://search.yahoo.com/mrss/\">
      <channel>
        <item>
          <title>Anker 621 MagGo Battery Pack for $29.99 + free shipping</title>
          <link>https://www.dealnews.com/Anker-621/22455034.html?iref=rss</link>
          <guid>https://www.dealnews.com/22455034.html?iref=rss</guid>
          <description><![CDATA[<img src='https://example.com/a.jpg'><p>At Amazon, get this Anker 621 for $29.99.</p>]]></description>
          <pubDate>Tue, 01 Dec 2026 05:10:24 -0500</pubDate>
          <dealnews:retailer>Amazon</dealnews:retailer>
          <dealnews:category>Chargers &amp; Power</dealnews:category>
          <media:content url=\"https://example.com/a.jpg\"/>
        </item>
      </channel>
    </rss>"""

    def test_dealnews_parser_keeps_retailer_and_guid(self):
        from sources import dealnews
        items = dealnews.parse_feed(self.RSS, limit=10, source="dealnews-amazon")
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["retailer"], "Amazon")
        self.assertEqual(item["source"], "dealnews-amazon")
        self.assertEqual(item["image"], "https://example.com/a.jpg")
        self.assertTrue(N.is_amazon_item(item))

    def test_slickdeals_post_markup_gives_the_asin(self):
        from sources import slickdeals
        content = ('<a href="https://slickdeals.net/click?sdtid=1" data-product-exitWebsite="amazon.com"'
                   ' data-store-slug="amazon" data-aps-asin="B009LQD2CC">Amazon</a>')
        self.assertEqual(slickdeals.asin_from_content(content), "B009LQD2CC")
        self.assertEqual(slickdeals.asin_from_content("no product here"), "")


class BuildDealTests(unittest.TestCase):
    CONFIG = {"affiliate_tag": "YOUR_TAG-20", "amazon_assoc_tag": "", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    def test_deal_record(self):
        raw = {
            "source": "dealnews",
            "title": "Anker 621 MagGo Battery Pack for $29.99 + free shipping",
            "link": "https://www.dealnews.com/products/Anker/123.html",
            "description": 'At Amazon, get this Anker 621 MagGo Battery Pack for $29.99. It is $20 less than the $49.99 list price. Use promo code "ANKER20" at checkout. Buy Now at Amazon Features Charging',
            "published": "Tue, 01 Dec 2026 09:00:00 GMT",
            "retailer": "Amazon",
            "source_category": "Chargers & Power",
            "image": "https://example.com/a.jpg",
        }
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["price"], 29.99)
        self.assertEqual(deal["list_price"], 49.99)
        self.assertEqual(deal["promo_code"], "ANKER20")
        self.assertEqual(deal["category"], "Tech")
        self.assertTrue(deal["buy_url"].startswith("https://www.amazon.com/s?k="))
        self.assertIn("summary_ko", deal)
        self.assertIn("threads_post", deal)
        self.assertNotIn("Buy Now", deal["description"])

    def test_unpriced_item_is_dropped(self):
        raw = {"source": "dealnews", "title": "Skechers Cyber Monday Sale: 30-50% Off + 15% Off",
               "link": "https://x/1", "description": "Skechers runs 30% off sitewide.", "retailer": "Skechers"}
        self.assertIsNone(N.build_deal(raw, self.CONFIG))


class MergeTests(unittest.TestCase):
    CONFIG = {"collector": {"retention_days": 7, "max_items": 100}}

    def test_duplicate_titles_collapse(self):
        a = {"id": "aaa", "title": "Klein Tools Screwdriver", "published_at": "2026-12-01T09:00:00Z",
             "image": "", "feedback": {"works": 1, "expired": 0}, "price": 20}
        b = {"id": "bbb", "title": "Klein Tools Screwdriver", "published_at": "2026-12-01T10:00:00Z",
             "image": "https://img", "feedback": {"works": 0, "expired": 0}, "price": 20}
        out = N.merge_deals([a], [b], self.CONFIG)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "bbb")
        self.assertEqual(out[0]["feedback"]["works"], 1)


class AsinResolveTests(unittest.TestCase):
    def test_relative_location_does_not_crash_the_follow(self):
        """DealNews sometimes answers with a relative Location such as /filenotfound."""
        import asin_resolve

        seen = []
        original = asin_resolve._hop

        def fake_hop(url, referer, timeout):
            seen.append(url)
            return "redirect", "/filenotfound"

        asin_resolve._hop = fake_hop
        try:
            result = asin_resolve._follow(
                "https://www.dealnews.com/lw/click.html?20,2,1234567", "", 5, 3
            )
        finally:
            asin_resolve._hop = original
        self.assertEqual(result, "")
        self.assertTrue(seen)
        self.assertTrue(all(u.startswith("https://www.dealnews.com/") for u in seen))


if __name__ == "__main__":
    unittest.main(verbosity=2)
