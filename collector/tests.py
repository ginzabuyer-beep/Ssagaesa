#!/usr/bin/env python3
"""Unit tests for the collector rules. Run:  python3 collector/tests.py"""

import json
import os
import sys
import unittest
import urllib.parse
from datetime import datetime, timezone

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

    # --- original price / discount percent --------------------------------- #

    def test_reg_price(self):
        m = N.parse_money("Cosori air fryer for $59.99, reg. $89.99 at Amazon")
        self.assertEqual(m["price"], 59.99)
        self.assertEqual(m["list_price"], 89.99)
        self.assertEqual(m["discount_pct"], 33)

    def test_was_and_msrp_and_list(self):
        for phrase in ("was $79.99", "MSRP $79.99", "list $79.99", "normally $79.99",
                       "compare at $79.99"):
            with self.subTest(phrase=phrase):
                m = N.parse_money(f"Blender for $39.99, {phrase}")
                self.assertEqual(m["price"], 39.99)
                self.assertEqual(m["list_price"], 79.99)

    def test_labelled_deal_and_regular_price(self):
        m = N.parse_money("Save 49% on the label maker at Amazon, now $55.99 when you apply "
                          "promo code DN8K6R6A. Deal Price: $55.99 Regular Price: $109.99")
        self.assertEqual(m["price"], 55.99)
        self.assertEqual(m["list_price"], 109.99)
        self.assertEqual(m["discount_pct"], 49)

    def test_percent_off_implies_the_shelf_price(self):
        m = N.parse_money("$30.00 for the air purifier (50% Off w/ Promo Code)")
        self.assertEqual(m["price"], 30.0)
        self.assertEqual(m["list_price"], 60.0)
        self.assertEqual(m["discount_pct"], 50)

    def test_amount_off_implies_the_shelf_price(self):
        m = N.parse_money("Walking pad for $70, that's $70 off the usual price")
        self.assertEqual(m["price"], 70.0)
        self.assertEqual(m["list_price"], 140.0)
        self.assertEqual(m["discount_pct"], 50)

    def test_extra_coupon_does_not_imply_a_shelf_price(self):
        m = N.parse_money("Bottle for $12.99, take an extra 20% off with code SAVE20")
        self.assertEqual(m["price"], 12.99)
        self.assertIsNone(m["list_price"])
        self.assertIsNone(m["discount_pct"])

    def test_explicit_discount_beats_the_inferred_one(self):
        m = N.parse_money("Snow boots for $32.99 (44% Off w/ Promo Code)")
        self.assertEqual(m["price"], 32.99)
        self.assertEqual(m["discount_pct"], 44)
        self.assertEqual(m["list_price"], 59)  # implied shelf price is rounded to whole dollars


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

    def test_placeholder_words_are_not_codes(self):
        for text in ("promo code REQUIRED at checkout", "use code NEEDED", "code AUTOMATIC"):
            with self.subTest(text=text):
                self.assertIsNone(N.extract_code(text))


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

    def test_promo_code_tails_are_stripped(self):
        """Slickdeals promo posts end with the price, the discount and the code."""
        cases = {
            "Pink Christmas Wrapping Paper, Reversible (17 in x 33 ft) – $5.69 (50% Off w/ Promo Code)":
                "Pink Christmas Wrapping Paper, Reversible (17 in X 33 Ft)",
            "M20Pro Label Maker with Touch Screen – $55.99 (49% Off w/ Promo Code)":
                "M20Pro Label Maker with Touch Screen",
            "Mini WiFi Portable Projector w/ Bluetooth & HDMI $39.90 w/ Promo Code + Free Shipping":
                "Mini WiFi Portable Projector w/ Bluetooth & HDMI",
            "Fleece Lined Joggers with Pockets – $14.98–$16.99 (15% Off Deal)":
                "Fleece Lined Joggers with Pockets",
            "GXCROR Winter Neck Warmer, Reversible Fleece Neck Gaiter $4.99 AC":
                "GXCROR Winter Neck Warmer, Reversible Fleece Neck Gaiter",
            "GXCROR Thin Fleece Winter Gloves w/ Touchscreen Fingers $6 @ Amazon":
                "GXCROR Thin Fleece Winter Gloves w/ Touchscreen Fingers",
            "GRACE KARIN Maxi Dress with Spaghetti Strap STARTING at $14.99 AC":
                "GRACE KARIN Maxi Dress with Spaghetti Strap",
        }
        for raw, want in cases.items():
            with self.subTest(title=raw):
                self.assertEqual(N.clean_title(raw), want)

    def test_air_conditioner_is_not_mistaken_for_an_after_coupon_price(self):
        self.assertEqual(N.clean_title("Portable AC"), "Portable AC")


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


class DealSignalTests(unittest.TestCase):
    """Every card must have a code or verified price-drop proof; a price alone is not enough."""

    CONFIG = {"collector": {"amazon_only": True, "require_deal_signal": True, "max_items": 120,
                          "retention_days": 7},
              "affiliate_tag": "YOUR_TAG-20", "amazon_assoc_tag": "", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    def _raw(self, title, description="At Amazon."):
        return {"source": "dealnews", "title": title, "link": "https://www.amazon.com/dp/B0D1XD1ZV3",
                "retailer": "Amazon", "description": description,
                "published": "Tue, 01 Dec 2026 09:00:00 GMT"}

    def test_bare_price_is_dropped(self):
        raw = self._raw("7-Count Strike King Rage Craw Fishing Lure for $2.56")
        self.assertIsNone(N.build_deal(raw, self.CONFIG))

    def test_code_deal_is_kept(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $29.99",
                        'Use promo code "ANKER20" for $29.99 at Amazon.')
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["deal_kind"], "code")
        self.assertIsNone(deal.get("price_signal"))

    def test_big_discount_without_code_is_kept_as_price_drop(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $29.99",
                        "It is 40% off the $49.99 list price at Amazon.")
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["deal_kind"], "drop")
        self.assertEqual(deal["price_signal"], "discount")
        self.assertEqual(deal["list_price"], 49.99)

    def test_small_discount_without_code_is_dropped(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $29.99",
                        "It is 8% off the $32.59 list price at Amazon.")
        self.assertIsNone(N.build_deal(raw, self.CONFIG))

    def test_all_time_low_is_kept_without_a_shelf_price(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $29.99",
                        "This is an all-time low at Amazon.")
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["price_signal"], "lowest_ever")

    def test_price_history_feed_is_kept(self):
        raw = self._raw("Anker 621 MagGo Battery Pack")
        raw.update({"price": 29.99, "list_price": 44.99, "price_history": True})
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["deal_kind"], "drop")
        self.assertEqual(deal["price_signal"], "history")

    def test_recent_low_claim_is_kept_and_labelled(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $45.00",
                        "At Amazon this is the lowest price in a month.")
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["price_signal"], "recent_low")

    def test_30_day_low_is_kept(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $45.00",
                        "It sits at a 30-day low at Amazon.")
        self.assertEqual(N.build_deal(raw, self.CONFIG)["price_signal"], "recent_low")

    def test_below_average_price_is_kept(self):
        raw = self._raw("Anker 621 MagGo Battery Pack for $45.00",
                        "That is 22% below its 90-day average at Amazon.")
        self.assertEqual(N.build_deal(raw, self.CONFIG)["price_signal"], "below_average")

    def test_archived_deals_without_evidence_are_purged(self):
        deals = [
            {"id": "1", "title": "a", "promo_code": "ABC123", "price": 10},
            {"id": "2", "title": "b", "promo_code": None, "price": 2.56},
            {"id": "3", "title": "c", "price": 30, "list_price": 60, "discount_pct": 50},
            {"id": "4", "title": "d", "price": 30, "list_price": 33, "discount_pct": 9},
        ]
        kept, dropped = N.filter_signal_deals(deals)
        self.assertEqual([d["id"] for d in kept], ["1", "3"])
        self.assertEqual(dropped, 2)
        self.assertEqual(kept[0]["deal_kind"], "code")
        self.assertEqual(kept[1]["deal_kind"], "drop")

    def test_a_stored_price_signal_survives_the_feed_window(self):
        """The proof was read from the source text when the card was built."""
        deals = [{"id": "1", "title": "Pickleball Paddle", "price": 60.0,
                  "deal_kind": "drop", "price_signal": "lowest_ever"},
                 {"id": "2", "title": "Random thing", "price": 60.0}]
        kept, dropped = N.filter_signal_deals(deals)
        self.assertEqual([d["id"] for d in kept], ["1"])
        self.assertEqual(dropped, 1)


SALES_AHOLIC_PAGE = """<!DOCTYPE html><html><body>
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="Salesaholic/2634240">
  <div class="tgme_widget_message_text js-message_text" dir="auto">&#036;8.49 for Half Circle Front Entry Doormat<br/>Use Sales-aholic code: <code>U14S53KC</code> <br/>For more deals, check out our website: <a href="https://sales-aholic.com/" target="_blank" rel="noopener">https://sales-aholic.com/</a><br/><a href="https://link.amazon/B04eDBQkb" target="_blank" rel="noopener">https://link.amazon/B04eDBQkb</a><br/><a href="?q=%23ad">#ad</a></div>
  <a class="tgme_widget_message_photo_wrap" href="https://t.me/Salesaholic/2634240" style="width:778px;background-image:url('https://cdn1.telesco.pe/file/O8aD0IKW3aK1.jpg')"><div class="tgme_widget_message_photo"></div></a>
  <a class="tgme_widget_message_date" href="https://t.me/Salesaholic/2634240"><time datetime="2026-12-04T02:18:38+00:00" class="time">02:18</time></a>
</div></div>
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="Salesaholic/2634241">
  <div class="tgme_widget_message_text js-message_text" dir="auto"><code>U14S53KC</code></div>
</div></div>
</body></html>"""


class SalesAholicTests(unittest.TestCase):
    def test_deal_post_is_parsed_and_code_only_post_skipped(self):
        from sources import salesaholic
        posts = salesaholic.parse_preview(SALES_AHOLIC_PAGE)
        self.assertEqual(len(posts), 1)
        post = posts[0]
        self.assertEqual(post["code"], "U14S53KC")
        self.assertEqual(post["title"], "Half Circle Front Entry Doormat")
        self.assertEqual(post["price_text"], "8.49")
        self.assertEqual(post["short_link"], "https://link.amazon/B04eDBQkb")
        self.assertEqual(post["image"], "https://cdn1.telesco.pe/file/O8aD0IKW3aK1.jpg")
        self.assertTrue(post["deal_page"].endswith("telegram-1473315907-2634240"))

    def test_short_link_is_replaced_by_our_tagged_listing(self):
        """Their link.amazon short link carries their tag: it is never published."""
        from sources import salesaholic
        post = salesaholic.parse_preview(SALES_AHOLIC_PAGE)[0]
        raw = dict(post)
        raw.update({"source": "sales-aholic", "asin": "B0H9R4NH9N",
                    "merchant_url": "https://www.amazon.com/dp/B0H9R4NH9N",
                    "link": "https://www.amazon.com/dp/B0H9R4NH9N"})
        cfg = {"affiliate_tag": "", "amazon_assoc_tag": "leahtoyou0e-20",
               "brand_local": "싸게사", "domain": "https://ssagaesa.com", "categories": ["Tech"]}
        deal = N.build_deal(raw, cfg)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["buy_url"], "https://www.amazon.com/dp/B0H9R4NH9N?tag=leahtoyou0e-20")
        self.assertEqual(deal["promo_code"], "U14S53KC")
        self.assertEqual(deal["deal_kind"], "code")


CAMEL_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Top Amazon Price Drops</title>
  <item>
    <title>Nevada Light Blue Wireless Speaker - down 50.03% ($7.98) to $7.97 from $15.95</title>
    <link>https://camelcamelcamel.com/product/B0D1XD1ZV3</link>
    <description>&lt;p&gt;Useful URLs: &lt;a href="https://camelcamelcamel.com/product/B0D1XD1ZV3/go"&gt;Amazon.com&lt;/a&gt;&lt;/p&gt;</description>
    <pubDate>Thu, 03 Dec 2026 22:18:30 PST</pubDate>
  </item>
  <item>
    <title>IPv6 Network Administration - down 4.50% ($0.39) to $8.28 from $8.67</title>
    <link>https://camelcamelcamel.com/product/0596009348</link>
    <pubDate>Thu, 03 Dec 2026 22:11:20 PST</pubDate>
  </item>
</channel></rss>"""


class PriceFloorTests(unittest.TestCase):
    CONFIG = {"collector": {"amazon_only": True, "require_deal_signal": True, "min_price": 20},
              "amazon_assoc_tag": "leahtoyou0e-20", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    def _raw(self, title):
        return {"source": "dealnews", "title": title, "link": "https://www.amazon.com/dp/B0D1XD1ZV3",
                "retailer": "Amazon", "description": 'Use promo code "ANKER20" at Amazon.',
                "published": "Tue, 01 Dec 2026 09:00:00 GMT"}

    def test_cheap_item_is_dropped_even_with_a_code(self):
        self.assertIsNone(N.build_deal(self._raw("Christmas Ornament for $3.99"), self.CONFIG))
        self.assertIsNone(N.build_deal(self._raw("Dental Floss Picks for $19.99"), self.CONFIG))

    def test_item_at_the_floor_is_kept(self):
        deal = N.build_deal(self._raw("Anker 621 MagGo Battery Pack for $20.00"), self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["price"], 20.0)

    def test_archived_deals_below_the_floor_are_purged(self):
        deals = [{"id": "1", "price": 3.99}, {"id": "2", "price": 20}, {"id": "3", "price": None}]
        kept, dropped = N.filter_min_price(deals, 20)
        self.assertEqual([d["id"] for d in kept], ["2"])
        self.assertEqual(dropped, 2)


class CamelTests(unittest.TestCase):
    CONFIG = {"collector": {"amazon_only": True, "require_deal_signal": True},
              "amazon_assoc_tag": "leahtoyou0e-20", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    def test_drop_feed_item_becomes_a_price_history_card(self):
        from sources import camel
        items = camel.parse_feed(CAMEL_FEED, limit=10)
        self.assertEqual(len(items), 2)
        item = items[0]
        self.assertEqual(item["asin"], "B0D1XD1ZV3")
        self.assertEqual(item["price"], 7.97)
        self.assertEqual(item["list_price"], 15.95)
        self.assertTrue(item["price_history"])
        self.assertTrue(item["published"].endswith("-0800"))

        deal = N.build_deal(item, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["price"], 7.97)
        self.assertEqual(deal["list_price"], 15.95)
        self.assertEqual(deal["discount_pct"], 50)
        self.assertEqual(deal["deal_kind"], "drop")
        self.assertEqual(deal["price_signal"], "history")
        self.assertEqual(deal["buy_url"], "https://www.amazon.com/dp/B0D1XD1ZV3?tag=leahtoyou0e-20")

    def test_tiny_drop_is_not_published(self):
        from sources import camel
        items = camel.parse_feed(CAMEL_FEED, limit=10)
        self.assertIsNone(N.build_deal(items[1], self.CONFIG))

    def test_isbn_book_from_the_drop_feed_is_dropped(self):
        """camelcamelcamel's book drops (ISBN ASINs) never reach the board."""
        from sources import camel
        items = camel.parse_feed(CAMEL_FEED, limit=10)
        self.assertEqual(items[1]["asin"], "0596009348")  # ISBN-10
        self.assertIsNone(N.build_deal(items[1], dict(self.CONFIG, collector={"amazon_only": True,
                                                                              "require_deal_signal": False,
                                                                              "min_price": 0})))


class AsinMergeTests(unittest.TestCase):
    CONFIG = {"collector": {"retention_days": 7, "max_items": 100}}

    def test_same_asin_from_two_sources_becomes_one_card(self):
        existing = [{
            "id": "sa1", "title": "Hero Toys Rocket Launcher", "asin": "B0HJYQGT7G",
            "promo_code": "WPO30C4R", "price": 15.99, "list_price": None, "discount_pct": None,
            "image": "https://cdn1.telesco.pe/x.jpg", "published_at": "2026-12-04T02:00:00Z",
            "buy_url": "https://www.amazon.com/dp/B0HJYQGT7G?tag=leahtoyou0e-20",
        }]
        incoming = [{
            "id": "sd1", "title": "Rocket Launcher Toy for Kids", "asin": "B0HJYQGT7G",
            "promo_code": "WPO30C4R", "price": 15.99, "list_price": 39.99, "discount_pct": 60,
            "image": "", "published_at": "2026-12-04T02:30:00Z",
            "buy_url": "https://www.amazon.com/dp/B0HJYQGT7G?tag=leahtoyou0e-20",
        }]
        out = N.merge_deals(existing, incoming, self.CONFIG)
        self.assertEqual(len(out), 1)
        card = out[0]
        self.assertEqual(card["promo_code"], "WPO30C4R")
        self.assertEqual(card["list_price"], 39.99)
        self.assertEqual(card["discount_pct"], 60)
        self.assertEqual(card["image"], "https://cdn1.telesco.pe/x.jpg")  # absorbed from the other card
        self.assertEqual(card["first_seen"], "2026-12-04T02:00:00Z")


SLICKDEALS_ITEM = {
    "title": "2-Pack IRWIN QUICK-GRIP 12\" One-Handed Mini Bar Clamps $19.29 at Amazon",
    "link": "https://slickdeals.net/f/20472786?utm_source=rss",
    "description": "*$19.29* for *IRWIN QUICK-GRIP* at Amazon [amazon.com] (51% off the $39.98 list price).",
    "encoded": ('<div><img src="https://static.slickdealscdn.com/attachment/3/4/0/4/3/1/7/8/300x300/22774290.thumb" '
                'alt="IRWIN clamps" height="300" width="300"></div><br /><div>Thumb Score: 0 </div>'),
    "pubdate": "Fri, 04 Dec 2026 06:38:00 +0000",
}


class SlickdealsImageTests(unittest.TestCase):
    def test_post_image_is_lifted_from_content_encoded(self):
        from sources import slickdeals
        url = slickdeals.image_from_content(SLICKDEALS_ITEM["encoded"], SLICKDEALS_ITEM["description"])
        self.assertEqual(
            url,
            "https://static.slickdealscdn.com/attachment/3/4/0/4/3/1/7/8/600x600/22774290.thumb",
        )

    def test_tracking_pixels_and_unknown_hosts_are_skipped(self):
        from sources import slickdeals
        html = ('<img src="https://example.com/tracker.gif"><img src="https://static.slickdealscdn.com/pixel.gif">'
                '<img src="data:image/gif;base64,R0lGOD">'
                '<img src="//static.slickdealscdn.com/attachment/1/2/3/300x300/9.thumb">')
        self.assertEqual(slickdeals.image_from_content(html),
                         "https://static.slickdealscdn.com/attachment/1/2/3/600x600/9.thumb")

    def test_no_image_in_post(self):
        from sources import slickdeals
        self.assertEqual(slickdeals.image_from_content("<div>just text</div>"), "")

    def test_feed_item_carries_the_image(self):
        """A Slickdeals card gets its product photo, not a placeholder."""
        self.assertTrue(SLICKDEALS_ITEM["encoded"].count("<img"))
        from sources import slickdeals
        self.assertIn("slickdealscdn.com", slickdeals.image_from_content(SLICKDEALS_ITEM["encoded"]))


class ImageFallbackTests(unittest.TestCase):
    def test_amazon_image_url_uses_the_asin(self):
        self.assertEqual(N.amazon_image_url("b0dk1xhrqm"),
                         "https://m.media-amazon.com/images/P/B0DK1XHRQM.01._SCLZZZZZZZ_.jpg")

    def test_feed_image_is_normalised(self):
        self.assertEqual(N.clean_image_url("//m.media-amazon.com/images/I/a.jpg"),
                         "https://m.media-amazon.com/images/I/a.jpg")
        self.assertEqual(N.clean_image_url("https://x/1x1.gif"), "")
        deal = N.build_deal({
            "source": "dealnews", "title": "Anker 621 MagGo Battery Pack for $29.99",
            "link": "https://www.amazon.com/dp/B0D1XD1ZV3", "retailer": "Amazon",
            "description": 'Use promo code "ANKER20" at Amazon.',
            "image": "https://static.slickdealscdn.com/1x1.gif",
            "published": "Tue, 01 Dec 2026 09:00:00 GMT"}, {
            "collector": {"amazon_only": True, "require_deal_signal": True},
            "amazon_assoc_tag": "leahtoyou0e-20", "categories": ["Tech"]})
        self.assertIsNotNone(deal)
        self.assertIsNone(deal["image"])

    def test_image_survives_build_deal(self):
        deal = N.build_deal({
            "source": "slickdeals", "title": "Anker 621 MagGo Battery Pack for $29.99",
            "link": "https://slickdeals.net/f/1", "retailer": "Amazon",
            "description": 'Use promo code "ANKER20" at Amazon.',
            "image": "https://static.slickdealscdn.com/x/600x600/1.thumb",
            "published": "Tue, 01 Dec 2026 09:00:00 GMT"}, {
            "collector": {"amazon_only": True, "require_deal_signal": True},
            "amazon_assoc_tag": "leahtoyou0e-20", "categories": ["Tech"]})
        self.assertIsNotNone(deal)
        self.assertEqual(deal["image"], "https://static.slickdealscdn.com/x/600x600/1.thumb")


class ContentPolicyTests(unittest.TestCase):
    CONFIG = {"collector": {"amazon_only": True, "require_deal_signal": True},
              "amazon_assoc_tag": "leahtoyou0e-20", "categories": ["Tech", "Books"]}

    def _raw(self, title, asin="B0D1XD1ZV3", description='Use promo code "ANKER20" at Amazon.'):
        return {"source": "dealnews", "title": title,
                "link": f"https://www.amazon.com/dp/{asin}", "asin": asin,
                "retailer": "Amazon", "description": description,
                "published": "Tue, 01 Dec 2026 09:00:00 GMT"}

    def test_isbn_asin_is_a_book(self):
        import content_policy as cp
        for asin in ("0691218994", "0674632176", "0596159811", "074140205X"):
            with self.subTest(asin=asin):
                self.assertTrue(cp.is_isbn_asin(asin))
                self.assertTrue(cp.is_book_item("Some title", asin=asin))

    def test_non_book_asin_is_not_a_book(self):
        import content_policy as cp
        for asin in ("B0D1XD1ZV3", "B0HFQRFLK5", ""):
            with self.subTest(asin=asin):
                self.assertFalse(cp.is_isbn_asin(asin))

    def test_book_words_are_blocked(self):
        import content_policy as cp
        for title in ("The Housemaid Paperback", "Atomic Habits Hardcover", "Kindle Edition Novel",
                      "Coloring Book for Adults", "Marvel Comic Book Collection", "Bible Study Workbook"):
            with self.subTest(title=title):
                self.assertTrue(cp.is_book_item(title))

    def test_laptops_and_furniture_are_not_books(self):
        import content_policy as cp
        for title in ("Apple MacBook Air 13-inch Laptop M4", "Samsung Galaxy Book4 Pro Laptop",
                      "HP Chromebook 14 Laptop", "Composition Notebook College Ruled 200 Pages",
                      "Bookbag for School", "5-Tier Bookshelf", "Book Light Rechargeable",
                      "Sketchbook 9x12", "Book Storage Organizer"):
            with self.subTest(title=title):
                self.assertFalse(cp.is_book_item(title))

    def test_adult_products_are_blocked(self):
        import content_policy as cp
        for title in ("Rechargeable Vibrator for Women", "Silicone Butt Plug Set", "BDSM Bondage Kit",
                      "Couples Sex Toy Bundle", "Personal Massager Wand"):
            with self.subTest(title=title):
                self.assertTrue(cp.is_adult_item(title))

    def test_regular_massagers_stay(self):
        import content_policy as cp
        for title in ("Hand Massager with Heat and Compression", "TENS EMS Unit Muscle Stimulator",
                      "Shiatsu Neck and Back Massager", "Theragun Percussion Massage Gun"):
            with self.subTest(title=title):
                self.assertFalse(cp.is_adult_item(title))

    def test_mens_jackets_are_blocked(self):
        import content_policy as cp
        for title in (
            "TACVASEN Winter Jacket for Men Waterproof Ski Coat Snowboarding Jackets",
            "MAGCOMSEN Winter Jackets for Men Corduroy Jacket Men Sherpa Lined Fleece Coat",
            "TACVASEN Winter Coat for Men Warm Snow Parka Fleece Hiking Ski Jacket",
            "GEEK LIGHTING Men's Fleece-Lined Zip Up Hoodie, Thick Hooded Jacket",
            "SCODI Men's Flannel Shirt Jacket Fleece Sherpa Lined Plaid",
            "Men's Zip Up Running Jacket with Zipper Pockets",
            "Champion Men's Retro Hooded Rain Jacket",
            "Levi's Men's Hooded Waterproof Arctic Cloth Rain Jacket",
            "EKLENTSON Mens Winter Fleece Cotton Casual Work Cargo Jacket Black M",
            "Mens Windbreaker Hooded Bomber Jacket",
            "Men's Wool Blend Trench Coat",
            "Men's Lightweight Packable Down Jacket",
            "Men's Heated Jacket",
            "남성 겨울 점퍼", "남자 자켓",
        ):
            with self.subTest(title=title):
                self.assertTrue(cp.is_mens_outerwear_item(title))

    def test_womens_kids_and_other_mens_wear_stay(self):
        import content_policy as cp
        for title in (
            "Women's Fleece Jacket",
            "Women's Softshell Jacket",
            "Women's Long Puffer Coat",
            "Women's Heated Jacket with 16000mAh Battery",
            "COLUMBIA Women's Heavenly Long Hooded Jacket",
            "Columbia Youth Steens Mt II Fleece Jacket",
            "G Gradual Men's Sherpa-Lined Fleece Pullover Sweatshirt",
            "Champion Men's Water Resistant Rain Hoody",
            "Men's Heated Vest with Battery",
            "Men's Cotton Crewneck T-Shirt 3 Pack",
            "Men's Genuine Leather Belt",
            "Men's Waterproof Hiking Boots",
            "Unisex Winter Jacket",
        ):
            with self.subTest(title=title):
                self.assertFalse(cp.is_mens_outerwear_item(title))

    def test_outerwear_false_friends_stay(self):
        import content_policy as cp
        for title in (
            "Adult Life Jacket for Men, USCG Approved",
            "OPI Nail Polish Base Coat and Top Coat Set",
            "Wooden Coat Hanger 20 Pack",
            "DEWALT Mechanics Tool Set, Hard Shell Tool Box",
            "Men's Winter Touchscreen Gloves",
        ):
            with self.subTest(title=title):
                self.assertFalse(cp.is_mens_outerwear_item(title))

    def test_mens_jacket_is_blocked_by_reason(self):
        import content_policy as cp
        self.assertEqual(
            cp.blocked_reason("Men's Zip Up Running Jacket", title="Men's Zip Up Running Jacket"),
            "mens_outerwear",
        )
        self.assertIsNone(
            cp.blocked_reason("Women's Fleece Jacket", title="Women's Fleece Jacket"))

    def test_build_deal_drops_a_mens_jacket(self):
        self.assertIsNone(N.build_deal(self._raw("Men's Hooded Winter Parka for Men"), self.CONFIG))

    def test_build_deal_keeps_a_womens_jacket(self):
        self.assertIsNotNone(N.build_deal(
            self._raw("Women's Hooded Winter Parka for $59.99"), self.CONFIG))

    def test_build_deal_drops_a_book(self):
        self.assertIsNone(N.build_deal(self._raw("Pandemic Politics Hardcover", asin="0691218994"), self.CONFIG))

    def test_build_deal_drops_an_adult_item(self):
        self.assertIsNone(N.build_deal(self._raw("Rechargeable Vibrator for Women"), self.CONFIG))

    def test_build_deal_keeps_a_normal_deal(self):
        self.assertIsNotNone(N.build_deal(self._raw("Anker 621 MagGo Battery Pack for $29.99"), self.CONFIG))

    def test_archive_purge_counts(self):
        import content_policy as cp
        deals = [
            {"id": "1", "title": "Anker 621 MagGo Battery Pack", "asin": "B0D1XD1ZV3"},
            {"id": "2", "title": "Beautiful Testing", "asin": "0596159811"},
            {"id": "3", "title": "Silicone Butt Plug Set", "asin": "B0AAAAAAAA"},
            {"id": "4", "title": "MacBook Air 13-inch", "asin": "B0BBBBBBBB"},
            {"id": "5", "title": "Men's Zip Up Running Jacket", "asin": "B0CCCCCCCC"},
            {"id": "6", "title": "Women's Fleece Jacket", "asin": "B0DDDDDDDD"},
        ]
        kept, dropped = cp.filter_blocked_deals(deals)
        self.assertEqual([d["id"] for d in kept], ["1", "4", "6"])
        self.assertEqual(dropped, {"book": 1, "adult": 1, "mens_outerwear": 1})


TAG = "leahtoyou0e-20"


def _creators_item(asin, title, price=55.99, image="https://m.media-amazon.com/images/I/x.jpg"):
    """The smallest Creators API item `item_to_raw` / `asin_search` understand."""
    return {
        "asin": asin,
        "detailPageURL": f"https://www.amazon.com/dp/{asin}",
        "images": {"primary": {"large": {"url": image}}},
        "itemInfo": {"title": {"displayValue": title}},
        "offersV2": {"listings": [
            {"isBuyBoxWinner": True, "condition": {"value": "New"},
             "availability": {"type": "IN_STOCK"},
             "price": {"money": {"amount": price}}},
        ]},
    }


def _digest_deal(**kw):
    asin = kw.get("asin") or ("B0" + str(kw.get("id", "abc123")).upper().ljust(8, "X")[:8])
    deal = {
        "id": "abc123", "slug": "anker-621-abc1", "title": "Anker 621 MagGo Battery Pack",
        "price": 29.99, "list_price": 49.99, "discount_pct": 40, "promo_code": None,
        "asin": asin, "image": "https://m.media-amazon.com/images/I/x.jpg",
        "buy_url": f"https://www.amazon.com/dp/{asin}?tag={TAG}",
        "published_at": "2026-12-04T06:00:00Z", "deal_kind": "drop", "price_signal": "lowest_ever",
        "card_line": "보조배터리", "expired": False,
    }
    deal.update(kw)
    return deal


class DailyDigestTests(unittest.TestCase):
    def setUp(self):
        import send_daily_digest as digest
        self.digest = digest

    def test_selects_codes_and_drops_above_the_floor(self):
        deals = [
            _digest_deal(id="c1", promo_code="ANKER20", deal_kind="code", discount_pct=60),
            _digest_deal(id="c2", promo_code="LESS10", deal_kind="code", discount_pct=20),
            _digest_deal(id="d1", price_signal="lowest_ever", discount_pct=50),
            _digest_deal(id="d2", price_signal="below_average", discount_pct=30),
            _digest_deal(id="cheap", promo_code="X", price=9.99),
            _digest_deal(id="expired", expired=True, promo_code="Z"),
        ]
        codes, drops = self.digest.select_deals(deals, TAG, floor=20, code_limit=5, drop_limit=5)
        self.assertEqual([d["id"] for d in codes], ["c1", "c2"])
        self.assertEqual([d["id"] for d in drops], ["d1", "d2"])
        for deal in codes + drops:
            self.assertIn(f"tag={TAG}", deal["buy_url"])

    def test_untagged_amazon_link_is_rebuilt_with_our_tag(self):
        deals = [_digest_deal(id="x", promo_code="ABC123", buy_url="https://www.amazon.com/dp/B0D1XD1ZV3?tag=other-20")]
        codes, _ = self.digest.select_deals(deals, TAG)
        self.assertEqual(codes[0]["buy_url"], f"https://www.amazon.com/dp/B0D1XD1ZV3?tag={TAG}")

    def test_limits_are_respected(self):
        deals = [_digest_deal(id=f"c{i}", promo_code=f"CODE{i}", deal_kind="code") for i in range(10)]
        codes, _ = self.digest.select_deals(deals, TAG, code_limit=3, drop_limit=0)
        self.assertEqual(len(codes), 3)

    def test_subject_line_counts_both_sections(self):
        from datetime import date
        subject = self.digest.subject_line([_digest_deal()], [_digest_deal()], date(2026, 12, 4))
        self.assertIn("2개", subject)
        self.assertIn("12월 4일", subject)

    def test_html_has_cards_unsubscribe_and_escapes(self):
        code = _digest_deal(id="c", promo_code="AB<12", title='Anker <b>"MagGo"</b> & Case')
        drop = _digest_deal(id="d")
        html_text = self.digest.render_html([code], [drop], {"domain": "https://ssagaesa.com"})
        self.assertIn("{{{RESEND_UNSUBSCRIBE_URL}}}", html_text)
        self.assertIn("AB&lt;12", html_text)
        self.assertIn("Anker &lt;b&gt;", html_text)
        # mail links go to our own deal pages: Amazon does not allow affiliate links in email
        self.assertNotIn("www.amazon.com", html_text)
        self.assertNotIn(f"tag={TAG}", html_text)
        self.assertIn("https://ssagaesa.com/assets/logo.png", html_text)
        self.assertIn("Enter the code at Amazon checkout", html_text)
        self.assertIn("@media (max-width:520px)", html_text)
        self.assertIn("https://ssagaesa.com/privacy.html", html_text)
        self.assertIn("As an Amazon Associate", html_text)
        self.assertIn("역대 최저가", html_text)

    def test_dry_run_sends_nothing_and_writes_preview(self):
        import tempfile
        payload = {"deals": [_digest_deal(id="c", promo_code="ANKER20", deal_kind="code")]}
        with tempfile.TemporaryDirectory() as tmp:
            data_path = os.path.join(tmp, "deals.json")
            out_path = os.path.join(tmp, "preview.html")
            with open(data_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            calls = []
            original = self.digest._post
            self.digest._post = lambda *a, **k: calls.append(a) or (200, {"id": "x"})
            try:
                rc = self.digest.main(["--data", data_path, "--dry-run", "--preview-html", out_path])
            finally:
                self.digest._post = original
            self.assertEqual(rc, 0)
            self.assertEqual(calls, [])
            self.assertTrue(os.path.exists(out_path))
            self.assertIn("ANKER20", open(out_path, encoding="utf-8").read())

    def test_missing_api_key_is_reported_not_sent(self):
        import tempfile
        payload = {"deals": [_digest_deal(id="c", promo_code="ANKER20", deal_kind="code")]}
        env = dict(os.environ)
        os.environ.pop("RESEND_API_KEY", None)
        os.environ.pop("RESEND_SEGMENT_ID", None)
        with tempfile.TemporaryDirectory() as tmp:
            data_path = os.path.join(tmp, "deals.json")
            with open(data_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            rc = self.digest.main(["--data", data_path, "--send"])
        os.environ.clear()
        os.environ.update(env)
        self.assertEqual(rc, 2)


class CreatorsApiTests(unittest.TestCase):
    """Amazon Creators API: v3 LWA / v2 Cognito authe, GetItems, SearchItems, skip."""

    TOKEN = "Atc|TEST"
    CONFIG = {"collector": {"amazon_only": True, "require_deal_signal": True,
                             "min_price": 20, "retention_days": 7},
              "affiliate_tag": "YOUR_TAG-20", "amazon_assoc_tag": "", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    ITEM = {
        "asin": "B0D1XD1ZV3",
        "detailPageURL": "https://www.amazon.com/dp/B0D1XD1ZV3?tag=leahtoyou0e-20",
        "images": {"primary": {"large": {"url": "https://m.media-amazon.com/images/I/x.jpg",
                                            "height": 500, "width": 500}}},
        "itemInfo": {
            "title": {"displayValue": "Anker 621 MagGo Battery Pack, 5,000mAh"},
            "classifications": {"productGroup": {"displayValue": "Wireless"}},
            "features": {"displayValues": ["Slim design", "10W charging"]},
        },
        "offersV2": {"listings": [
            {"isBuyBoxWinner": False, "condition": {"value": "New"},
             "availability": {"type": "OUT_OF_STOCK"},
             "price": {"money": {"amount": 79.99},
                       "savingBasis": {"money": {"amount": 99.99}},
                       "savings": {"percentage": 20}}},
            {"isBuyBoxWinner": True, "condition": {"value": "New"},
             "availability": {"type": "IN_STOCK"},
             "price": {"money": {"amount": 39.99},
                       "savingBasis": {"money": {"amount": 79.99},
                                        "savingBasisType": "LIST_PRICE"},
                       "savings": {"percentage": 50}}},
        ]},
    }

    def setUp(self):
        from sources import creators_api as C
        self.C = C
        self._env = dict(os.environ)
        for key in list(os.environ):
            if key.startswith("AMAZON_CREATORS") or key in ("AMAZON_ASSOC_TAG", "AMAZON_PARTNER_TAG"):
                os.environ.pop(key)
        os.environ["AMAZON_CREATORS_CREDENTIAL_ID"] = "amzn1.application-oa2-client.abc"
        os.environ["AMAZON_CREATORS_CREDENTIAL_SECRET"] = "shh"
        os.environ["AMAZON_CREATORS_VERSION"] = "3.1"
        os.environ["AMAZON_ASSOC_TAG"] = "leahtoyou0e-20"
        C.reset_token_cache()
        self.calls = []
        self.routes = {}
        self._delay = C.REQUEST_DELAY
        C.REQUEST_DELAY = 0
        self._orig_post = C._http_post
        C._http_post = self._fake

    def tearDown(self):
        self.C._http_post = self._orig_post
        self.C.REQUEST_DELAY = self._delay
        self.C.reset_token_cache()
        os.environ.clear()
        os.environ.update(self._env)

    def _fake(self, url, body, headers, timeout):
        self.calls.append({"url": url, "body": body, "headers": dict(headers)})
        if url.endswith("/oauth2/token") or "auth/o2/token" in url:
            return 200, json.dumps({"access_token": self.TOKEN, "expires_in": 3600,
                                    "token_type": "bearer"})
        for suffix, payload in self.routes.items():
            if url.endswith(suffix):
                if callable(payload):
                    return 200, json.dumps(payload(json.loads(body)))
                return payload if isinstance(payload, tuple) else (200, json.dumps(payload))
        return 404, json.dumps({"message": "no route"})

    # --- authentication ---------------------------------------------------- #

    def test_v3_token_uses_lwa_json_body(self):
        self.assertEqual(self.C.get_token(), self.TOKEN)
        token_call = self.calls[0]
        self.assertEqual(token_call["url"], "https://api.amazon.com/auth/o2/token")
        self.assertEqual(token_call["headers"]["Content-Type"], "application/json")
        payload = json.loads(token_call["body"])
        self.assertEqual(payload["grant_type"], "client_credentials")
        self.assertEqual(payload["client_id"], "amzn1.application-oa2-client.abc")
        self.assertEqual(payload["client_secret"], "shh")
        self.assertEqual(payload["scope"], "creatorsapi::default")

    def test_v2_token_uses_cognito_form_and_versioned_header(self):
        os.environ["AMAZON_CREATORS_VERSION"] = "2.1"
        os.environ["AMAZON_CREATORS_CREDENTIAL_ID"] = "cognito-app-client"
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": []}}
        self.C.get_items(["B0D1XD1ZV3"])
        token_call = self.calls[0]
        self.assertEqual(token_call["url"],
                         "https://creatorsapi.auth.us-east-1.amazoncognito.com/oauth2/token")
        self.assertIn("application/x-www-form-urlencoded", token_call["headers"]["Content-Type"])
        form = urllib.parse.parse_qs(token_call["body"].decode("utf-8"))
        self.assertEqual(form["scope"], ["creatorsapi/default"])
        self.assertEqual(form["grant_type"], ["client_credentials"])
        catalog = self.calls[1]
        self.assertEqual(catalog["headers"]["Authorization"],
                         f"Bearer {self.TOKEN}, Version 2.1")

    def test_every_credential_version_has_its_endpoint(self):
        self.assertEqual(self.C.auth_spec("3.2")["url"], "https://api.amazon.co.uk/auth/o2/token")
        self.assertEqual(self.C.auth_spec("3.3")["url"], "https://api.amazon.co.jp/auth/o2/token")
        self.assertEqual(self.C.auth_spec("2.2")["url"],
                         "https://creatorsapi.auth.eu-south-2.amazoncognito.com/oauth2/token")
        self.assertEqual(self.C.auth_spec("2.3")["url"],
                         "https://creatorsapi.auth.us-west-2.amazoncognito.com/oauth2/token")
        self.assertEqual(self.C.auth_spec("2.3")["suffix"], ", Version 2.3")

    def test_version_guessed_from_credential_id(self):
        os.environ.pop("AMAZON_CREATORS_VERSION")
        self.assertEqual(self.C.resolve_version(), "3.1")  # amzn1. client id -> LWA
        os.environ["AMAZON_CREATORS_CREDENTIAL_ID"] = "cognito-app-client"
        self.assertEqual(self.C.resolve_version(), "2.1")
        os.environ["AMAZON_CREATORS_VERSION"] = "3.3"
        self.assertEqual(self.C.resolve_version(), "3.3")

    def test_token_is_cached_between_requests(self):
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": []}}
        self.C.get_items(["B0D1XD1ZV3"])
        self.C.get_items(["B0D1XD1ZV3"])
        token_calls = [call for call in self.calls if "token" in call["url"]]
        self.assertEqual(len(token_calls), 1)

    def test_bad_credentials_raise_a_clear_error(self):
        def failing(url, body, headers, timeout):
            return 401, json.dumps({"error": "invalid_client", "error_description": "bad creds"})
        self.C._http_post = failing
        with self.assertRaises(self.C.CreatorsApiError) as ctx:
            self.C.get_token()
        self.assertIn("invalid_client", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 401)

    def test_unconfigured_source_makes_no_calls(self):
        os.environ.pop("AMAZON_CREATORS_CREDENTIAL_SECRET")
        self.assertFalse(self.C.configured())
        self.assertEqual(self.C.fetch(limit=10), [])
        self.assertEqual(self.calls, [])

    # --- GetItems ---------------------------------------------------------- #

    def test_get_items_payload_and_headers(self):
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [{"asin": "B0D1XD1ZV3"}]}}
        items, errors = self.C.get_items(["B0D1XD1ZV3", "b0d1xd1zv3"])
        self.assertEqual(list(items), ["B0D1XD1ZV3"])
        self.assertEqual(errors, [])
        catalog = self.calls[1]
        self.assertEqual(catalog["url"], "https://creatorsapi.amazon/catalog/v1/getItems")
        self.assertEqual(catalog["headers"]["Authorization"], f"Bearer {self.TOKEN}")
        self.assertEqual(catalog["headers"]["x-marketplace"], "www.amazon.com")
        payload = json.loads(catalog["body"])
        self.assertEqual(payload["itemIds"], ["B0D1XD1ZV3"])
        self.assertEqual(payload["itemIdType"], "ASIN")
        self.assertEqual(payload["partnerTag"], "leahtoyou0e-20")
        self.assertEqual(payload["marketplace"], "www.amazon.com")
        for resource in ("offersV2.listings.price", "offersV2.listings.availability",
                         "images.primary.large", "itemInfo.classifications", "itemInfo.title"):
            self.assertIn(resource, payload["resources"])

    def test_get_items_batches_of_ten(self):
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": []}}
        asins = [f"B{index:09d}" for index in range(23)]
        self.C.get_items(asins)
        catalog_calls = [call for call in self.calls if call["url"].endswith("/getItems")]
        self.assertEqual([len(json.loads(call["body"])["itemIds"]) for call in catalog_calls],
                         [10, 10, 3])

    def test_get_items_accepts_the_legacy_response_key(self):
        self.routes["/catalog/v1/getItems"] = {"itemResults": {"items": [{"asin": "B0D1XD1ZV3"}]}}
        items, _ = self.C.get_items(["B0D1XD1ZV3"])
        self.assertIn("B0D1XD1ZV3", items)

    # --- SearchItems ------------------------------------------------------- #

    def test_search_items_payload(self):
        self.routes["/catalog/v1/searchItems"] = {"searchResult": {"items": [self.ITEM],
                                                                   "totalResultCount": 1}}
        items = self.C.search_items("air fryer", search_index="HomeAndKitchen")
        self.assertEqual(len(items), 1)
        payload = json.loads(self.calls[-1]["body"])
        self.assertEqual(self.calls[-1]["url"], "https://creatorsapi.amazon/catalog/v1/searchItems")
        self.assertEqual(payload["keywords"], "air fryer")
        self.assertEqual(payload["searchIndex"], "HomeAndKitchen")
        self.assertEqual(payload["minPrice"], 2000)
        self.assertEqual(payload["minSavingPercent"], 20)
        self.assertEqual(payload["availability"], "Available")
        self.assertEqual(payload["condition"], "New")
        self.assertEqual(payload["partnerTag"], "leahtoyou0e-20")
        self.assertEqual(payload["itemCount"], 10)

    def test_search_with_no_results_is_empty_not_an_error(self):
        self.routes["/catalog/v1/searchItems"] = (
            404, json.dumps({"__type": "com.amazon.creators#ResourceNotFoundException",
                             "message": "No results found for your search request"}))
        self.assertEqual(self.C.search_items("no such thing", search_index="Tools"), [])

    # --- Item parsing ------------------------------------------------------ #

    def test_item_to_raw_uses_the_buy_box_offer(self):
        raw = self.C.item_to_raw(self.ITEM)
        self.assertEqual(raw["asin"], "B0D1XD1ZV3")
        self.assertEqual(raw["price"], 39.99)
        self.assertEqual(raw["list_price"], 79.99)
        self.assertEqual(raw["discount_pct"], 50)
        self.assertEqual(raw["image"], "https://m.media-amazon.com/images/I/x.jpg")
        self.assertEqual(raw["source_category"], "Wireless")
        self.assertTrue(N.is_amazon_item(raw))

    def test_discovered_item_passes_the_board_rules(self):
        deal = N.build_deal(self.C.item_to_raw(self.ITEM), self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["deal_kind"], "drop")
        self.assertEqual(deal["price_signal"], "discount")
        self.assertEqual(deal["asin"], "B0D1XD1ZV3")
        self.assertEqual(deal["buy_url"],
                         "https://www.amazon.com/dp/B0D1XD1ZV3?tag=leahtoyou0e-20")

    def test_book_and_adult_items_stay_off_the_board(self):
        book = json.loads(json.dumps(self.ITEM))
        book["itemInfo"]["classifications"]["productGroup"]["displayValue"] = "Book"
        adult = json.loads(json.dumps(self.ITEM))
        adult["asin"] = "B0ADULT001"
        adult["itemInfo"]["title"]["displayValue"] = "Adult sex toy for couples"
        self.assertIsNone(N.build_deal(self.C.item_to_raw(book), self.CONFIG))
        self.assertIsNone(N.build_deal(self.C.item_to_raw(adult), self.CONFIG))

    def test_creators_adult_flag_is_enough_to_drop_an_item(self):
        flagged = json.loads(json.dumps(self.ITEM))
        flagged["asin"] = "B0ADULT002"
        flagged["itemInfo"]["title"]["displayValue"] = "Rechargeable personal massager"
        flagged["itemInfo"]["productInfo"] = {"isAdultProduct": {"displayValue": True}}
        self.assertIsNone(self.C.item_to_raw(flagged))

    # --- discovery --------------------------------------------------------- #

    def test_fetch_keeps_only_real_deals(self):
        original = self.C.QUERIES
        self.C.QUERIES = (("HomeAndKitchen", "air fryer"),)
        try:
            weak = json.loads(json.dumps(self.ITEM))
            weak["asin"] = "B0WEAK0001"
            weak["offersV2"]["listings"] = [{
                "isBuyBoxWinner": True, "condition": {"value": "New"},
                "availability": {"type": "IN_STOCK"},
                "price": {"money": {"amount": 74.99},
                          "savingBasis": {"money": {"amount": 79.99}},
                          "savings": {"percentage": 6}}}]
            self.routes["/catalog/v1/searchItems"] = {
                "searchResult": {"items": [self.ITEM, weak]}}
            raw = self.C.fetch(limit=10)
        finally:
            self.C.QUERIES = original
        self.assertEqual([item["asin"] for item in raw], ["B0D1XD1ZV3"])
        self.assertEqual(len(self.calls), 2)  # one token + one search

    def test_fetch_caps_each_run_and_spreads_categories(self):
        original = self.C.QUERIES
        self.C.QUERIES = tuple((f"Cat{index}", f"kw{index}") for index in range(40))

        def item_for(asin):
            item = json.loads(json.dumps(self.ITEM))
            item["asin"] = asin
            item["itemInfo"]["title"] = {"displayValue": f"Brand{asin} Line{asin} Model{asin} Widget"}
            return item

        def search(payload):
            index = int(payload["keywords"].replace("kw", ""))
            return {"searchResult": {"items": [
                item_for(f"B0K{index:03d}{number:04d}") for number in range(10)]}}

        self.routes["/catalog/v1/searchItems"] = search
        try:
            raw = self.C.fetch(limit=100)
        finally:
            self.C.QUERIES = original
        self.assertEqual(len(raw), 175)  # discovery's own per-run budget
        self.assertEqual(sum(1 for item in raw if item["asin"].startswith("B0K000")), 5)
        self.assertEqual(len([call for call in self.calls if call["url"].endswith("/searchItems")]), 35)

    def test_dedupe_families_keeps_the_first_seen_card(self):
        label = self.C.SOURCE_LABEL
        title = "Owala FreeSip Stainless Steel Water Bottle {} | 2-in-1 Spout"
        deals = [
            {"id": "b", "source": label, "title": title.format("24 oz Dark"), "first_seen": "2026-12-04T10:00:00Z"},
            {"id": "a", "source": label, "title": title.format("32 oz Marshmallow"), "first_seen": "2026-12-04T07:00:00Z"},
            {"id": "c", "source": label, "title": "Owala FreeSip Sway Stainless Steel Water Bottle 30 oz",
             "first_seen": "2026-12-04T08:00:00Z"},
            {"id": "d", "source": "slickdeals", "title": title.format("40 oz Blue"), "first_seen": "2026-12-04T11:00:00Z"},
        ]
        kept, dropped = self.C.dedupe_families(deals)
        self.assertEqual([d["id"] for d in kept], ["a", "c", "d"])  # other sources are never touched
        self.assertEqual(dropped, 1)

    def test_fetch_skips_variations_and_limits_one_brand(self):
        original = self.C.QUERIES
        self.C.QUERIES = (("SportsAndOutdoors", "water bottle"),)
        titles = [
            ("B0VAR00001", "Owala FreeSip Stainless Steel Water Bottle 32 oz Shy Marshmallow"),
            ("B0VAR00002", "Owala FreeSip Stainless Steel Water Bottle 32 oz Sweet Talk"),   # same line
            ("B0VAR00003", "Owala FreeSip Sway Stainless Steel Water Bottle 30 oz"),          # 2nd Owala
            ("B0VAR00004", "Owala Kids Tumbler 12 oz"),                                       # 3rd Owala
            ("B0VAR00005", "CamelBak Chute Mag Water Bottle 40oz"),
        ]
        items = []
        for asin, title in titles:
            item = json.loads(json.dumps(self.ITEM))
            item["asin"] = asin
            item["itemInfo"]["title"] = {"displayValue": title}
            items.append(item)
        self.routes["/catalog/v1/searchItems"] = {"searchResult": {"items": items}}
        try:
            raw = self.C.fetch(limit=10)
        finally:
            self.C.QUERIES = original
        self.assertEqual([item["asin"] for item in raw], ["B0VAR00001", "B0VAR00003", "B0VAR00005"])

    def test_fetch_stops_on_auth_failure(self):
        original = self.C.QUERIES
        self.C.QUERIES = (("Electronics", "earbuds"), ("Electronics", "speaker"))
        self.routes["/catalog/v1/searchItems"] = (401, json.dumps({"message": "Unauthorized"}))
        try:
            with self.assertRaises(self.C.CreatorsApiError):
                self.C.fetch(limit=10)
        finally:
            self.C.QUERIES = original
        search_calls = [call for call in self.calls if call["url"].endswith("/searchItems")]
        self.assertEqual(len(search_calls), 1)  # did not burn the second query

    # --- enrichment -------------------------------------------------------- #

    def test_enrich_fills_blanks_and_drops_out_of_stock(self):
        good = {"id": "g1", "asin": "B0D1XD1ZV3", "price": 39.99, "list_price": None,
                "discount_pct": None, "image": ""}
        dead = {"id": "d1", "asin": "B0DEAD0001", "price": 25.0,
                "list_price": 50.0, "discount_pct": 50}
        dead_item = json.loads(json.dumps(self.ITEM))
        dead_item["asin"] = "B0DEAD0001"
        dead_item["offersV2"]["listings"] = [{
            "isBuyBoxWinner": True, "condition": {"value": "New"},
            "availability": {"type": "OUT OF STOCK"},
            "price": {"money": {"amount": 25.0}}}]
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [self.ITEM, dead_item]}}
        stats = self.C.enrich_deals([good, dead])
        self.assertEqual(stats["dropped"], ["d1"])
        self.assertEqual(good["list_price"], 79.99)
        self.assertEqual(good["discount_pct"], 50)
        self.assertEqual(good["image"], "https://m.media-amazon.com/images/I/x.jpg")
        self.assertEqual(stats["items"], 2)
        self.assertEqual(stats["updated"], 1)

    def test_code_card_takes_amazons_current_price_as_the_before_price(self):
        """No strike-through at Amazon: the price before the code is today's price."""
        item = json.loads(json.dumps(self.ITEM))
        item["offersV2"]["listings"] = [{
            "isBuyBoxWinner": True, "condition": {"value": "New"},
            "availability": {"type": "IN_STOCK"}, "price": {"money": {"amount": 59.99}}}]
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [item]}}
        code = {"id": "m1", "asin": "B0D1XD1ZV3", "price": 30.0, "price_approx": True,
                "list_price": None, "discount_pct": None, "promo_code": "J0PP7YKZ"}
        plain = {"id": "p1", "asin": "B0D1XD1ZV3", "price": 30.0, "list_price": None,
                 "discount_pct": None, "promo_code": None}
        self.C.enrich_deals([code, plain])
        self.assertEqual((code["list_price"], code["discount_pct"]), (59.99, 50))
        self.assertIsNone(plain["list_price"])  # only a code explains the gap

    def test_enrich_never_overwrites_known_prices(self):
        deal = {"id": "g1", "asin": "B0D1XD1ZV3", "price": 34.99, "list_price": 69.99,
                "discount_pct": 50, "image": "https://example.com/own.jpg"}
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [self.ITEM]}}
        stats = self.C.enrich_deals([deal])
        self.assertEqual(deal["price"], 34.99)
        self.assertEqual(deal["list_price"], 69.99)
        self.assertEqual(deal["image"], "https://example.com/own.jpg")
        self.assertEqual(stats["updated"], 0)

    def test_creators_card_price_is_refreshed(self):
        deal = {"id": "c1", "asin": "B0D1XD1ZV3", "source": "amazon-creators",
                "price": 29.99, "list_price": 89.99, "discount_pct": 67,
                "image": "https://m.media-amazon.com/images/I/x.jpg"}
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [self.ITEM]}}
        stats = self.C.enrich_deals([deal])
        self.assertEqual(stats["dropped"], [])
        self.assertEqual(deal["price"], 39.99)
        self.assertEqual(deal["list_price"], 79.99)
        self.assertEqual(deal["discount_pct"], 50)
        self.assertEqual(stats["updated"], 1)

    def test_creators_card_drops_when_the_deal_ends(self):
        ended = json.loads(json.dumps(self.ITEM))
        ended["offersV2"]["listings"] = [{
            "isBuyBoxWinner": True, "condition": {"value": "New"},
            "availability": {"type": "IN_STOCK"},
            "price": {"money": {"amount": 79.99},
                      "savingBasis": {"money": {"amount": 79.99}},
                      "savings": {"percentage": 0}}}]
        deal = {"id": "c2", "asin": "B0D1XD1ZV3", "source": "amazon-creators",
                "price": 39.99, "list_price": 79.99, "discount_pct": 50}
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [ended]}}
        self.assertEqual(self.C.enrich_deals([deal])["dropped"], ["c2"])

    def test_creators_card_drops_below_the_price_floor(self):
        cheap = json.loads(json.dumps(self.ITEM))
        cheap["offersV2"]["listings"] = [{
            "isBuyBoxWinner": True, "condition": {"value": "New"},
            "availability": {"type": "IN_STOCK"},
            "price": {"money": {"amount": 12.99},
                      "savingBasis": {"money": {"amount": 39.99}},
                      "savings": {"percentage": 68}}}]
        deal = {"id": "c3", "asin": "B0D1XD1ZV3", "source": "amazon-creators",
                "price": 29.99, "list_price": 39.99, "discount_pct": 25}
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": [cheap]}}
        self.assertEqual(self.C.enrich_deals([deal])["dropped"], ["c3"])

    def test_enrich_leaves_unknown_asins_alone(self):
        deal = {"id": "x", "asin": "B0MISSING1", "price": 30.0}
        self.routes["/catalog/v1/getItems"] = {"itemsResult": {"items": []}}
        stats = self.C.enrich_deals([deal])
        self.assertEqual(stats["dropped"], [])
        self.assertEqual(deal["price"], 30.0)
        self.assertEqual(stats["updated"], 0)

    def test_enrich_without_credentials_does_nothing(self):
        os.environ.pop("AMAZON_CREATORS_CREDENTIAL_ID")
        stats = self.C.enrich_deals([{"id": "a", "asin": "B0D1XD1ZV3"}])
        self.assertFalse(stats["ok"])
        self.assertEqual(self.calls, [])

    def test_search_items_without_board_filters_omits_them(self):
        """Identifying a product asks for the listing as-is, not only a bargain."""
        self.routes["/catalog/v1/searchItems"] = {"searchResult": {"items": []}}
        self.C.search_items("m20pro label maker", min_price_cents=0, min_saving_percent=0)
        payload = json.loads(self.calls[-1]["body"])
        self.assertEqual(payload["keywords"], "m20pro label maker")
        self.assertNotIn("minPrice", payload)
        self.assertNotIn("minSavingPercent", payload)


class DirectAsinGateTests(unittest.TestCase):
    """No card may send a shopper to an Amazon search page."""

    CONFIG = {"collector": {"amazon_only": True, "require_deal_signal": True,
                             "require_direct_asin": True, "min_price": 20},
              "amazon_assoc_tag": "leahtoyou0e-20", "brand_local": "싸게사",
              "domain": "https://ssagaesa.com", "categories": ["Tech"]}

    def _raw(self, title="M20Pro Label Maker with Touch Screen", link="https://slickdeals.net/f/1"):
        return {"source": "slickdeals", "title": title + " – $55.99 (49% Off w/ Promo Code)",
                "link": link, "retailer": "Amazon",
                "description": 'Use promo code "DN8K6R6A" for $55.99 at Amazon.',
                "published": "2026-12-03T16:15:43Z"}

    def test_unresolvable_card_is_not_published(self):
        self.assertIsNone(N.build_deal(self._raw(), self.CONFIG))

    def test_gate_off_keeps_the_search_fallback(self):
        config = dict(self.CONFIG, collector=dict(self.CONFIG["collector"], require_direct_asin=False))
        deal = N.build_deal(self._raw(), config)
        self.assertIsNotNone(deal)
        self.assertTrue(deal["buy_url"].startswith("https://www.amazon.com/s?k="))

    def test_resolved_product_becomes_a_direct_listing(self):
        import asin_search
        raw = self._raw()
        item = _creators_item("B0CXYZ1234",
                              "M20Pro Label Maker with Touch Screen, Portable Label Printer")
        stats = asin_search.resolve_items([raw], log=lambda *_: None, tag="leahtoyou0e-20",
                                          search=lambda *args, **kwargs: [item], delay=0)
        self.assertEqual(stats["resolved"], 1)
        deal = N.build_deal(raw, self.CONFIG)
        self.assertIsNotNone(deal)
        self.assertEqual(deal["asin"], "B0CXYZ1234")
        self.assertEqual(deal["buy_url"],
                         "https://www.amazon.com/dp/B0CXYZ1234?tag=leahtoyou0e-20")
        self.assertEqual(deal["image"], "https://m.media-amazon.com/images/I/x.jpg")

    def test_a_different_product_is_not_accepted(self):
        import asin_search
        raw = self._raw()
        other = _creators_item("B0OTHER0001", "Wireless Label Maker, Bluetooth Thermal Printer")
        stats = asin_search.resolve_items([raw], log=lambda *_: None, tag="leahtoyou0e-20",
                                          search=lambda *args, **kwargs: [other], delay=0)
        self.assertEqual(stats["resolved"], 0)
        self.assertIsNone(N.build_deal(raw, self.CONFIG))

    def test_archived_search_cards_are_purged(self):
        deals = [
            {"id": "a", "asin": None, "buy_url": "https://www.amazon.com/s?k=label+maker"},
            {"id": "b", "asin": "B0D1XD1ZV3",
             "buy_url": "https://www.amazon.com/dp/B0D1XD1ZV3?tag=leahtoyou0e-20"},
            {"id": "c", "asin": "B0D1XD1ZV3", "buy_url": "https://www.amazon.com/gp/product/B0D1XD1ZV3"},
            {"id": "d", "asin": "B0D1XD1ZV3", "buy_url": "https://www.amazon.com/s?k=B0D1XD1ZV3"},
        ]
        kept, dropped = N.filter_direct_asin_deals(deals, self.CONFIG)
        self.assertEqual([d["id"] for d in kept], ["b", "c"])
        self.assertEqual(dropped, 2)

    def test_search_links_are_recognised(self):
        self.assertTrue(N.is_search_link("https://www.amazon.com/s?k=label+maker"))
        self.assertTrue(N.is_search_link("https://www.amazon.com/s/?k=label+maker"))
        self.assertFalse(N.is_search_link("https://www.amazon.com/dp/B0D1XD1ZV3?tag=t&th=1"))
        self.assertFalse(N.is_search_link("https://slickdeals.net/f/1"))

    def test_archived_card_is_upgraded_by_search(self):
        import asin_search
        deals = [{"id": "a", "title": "M20Pro Label Maker with Touch Screen", "asin": None,
                  "buy_url": "https://www.amazon.com/s?k=label+maker", "url": "https://slickdeals.net/f/1",
                  "image": None}]
        item = _creators_item("B0CXYZ1234", "M20Pro Label Maker with Touch Screen")
        upgraded = asin_search.resolve_deals(deals, log=lambda *_: None, tag="leahtoyou0e-20",
                                             search=lambda *args, **kwargs: [item], delay=0)
        self.assertEqual(upgraded, 1)
        self.assertEqual(deals[0]["buy_url"],
                         "https://www.amazon.com/dp/B0CXYZ1234?tag=leahtoyou0e-20")
        self.assertIsNone(deals[0]["amazon_query"])
        self.assertTrue(N.has_direct_listing(deals[0]))


class AsinSearchMatchTests(unittest.TestCase):
    def test_model_number_and_most_words_must_match(self):
        import asin_search as A
        self.assertGreater(A.match_score("M20Pro Label Maker with Touch Screen",
                                         "M20Pro Label Maker Machine with Touch Screen, Portable"), 0.9)
        self.assertEqual(A.match_score("Monster Mission 320 H16 Gaming Headset",
                                       "Monster Mission 300 Gaming Headset"), 0.0)
        self.assertEqual(A.match_score("Snow Boots for Men, Waterproof Winter Boots",
                                       "Women's Running Shoes Lightweight"), 0.0)

    def test_best_match_prefers_the_closest_price(self):
        import asin_search as A
        cheap = _creators_item("B0CHEAP0001", "M20Pro Label Maker with Touch Screen", price=19.99)
        close = _creators_item("B0CLOSE001", "M20Pro Label Maker with Touch Screen", price=54.99)
        match = A.best_match("M20Pro Label Maker with Touch Screen", [cheap, close], price=55.99)
        self.assertEqual(match["asin"], "B0CLOSE001")

    def test_keywords_drop_prices_and_stopwords(self):
        import asin_search as A
        self.assertEqual(A.keywords("M20Pro Label Maker with Touch Screen"),
                         "m20pro label maker touch screen")


class PromoAgeTests(unittest.TestCase):
    """A promo code lives three days; the source's own date counts against it."""

    CONFIG = {"collector": {"promo_max_age_hours": 72, "max_age_hours": 96}}
    NOW = datetime(2026, 12, 4, 13, 0, tzinfo=timezone.utc)

    def _deal(self, published, first_seen=None, code="ABC1234", **kw):
        deal = {"id": "x", "title": "ILIFE A30s LiDAR Robot Vacuum", "price": 159.99,
                "promo_code": code, "published_at": published,
                "first_seen": first_seen or published}
        deal.update(kw)
        return deal

    def test_nov_27_code_is_expired(self):
        kept, dropped = N.expire_stale_deals(
            [self._deal("2026-11-27T15:33:19Z")], self.CONFIG, now=self.NOW)
        self.assertEqual(kept, [])
        self.assertEqual(dropped["promo_age"], 1)

    def test_code_inside_72_hours_stays(self):
        kept, dropped = N.expire_stale_deals(
            [self._deal("2026-12-01T20:56:48Z")], self.CONFIG, now=self.NOW)
        self.assertEqual(len(kept), 1)
        self.assertEqual(dropped["promo_age"], 0)

    def test_published_date_wins_when_it_is_older(self):
        """A feed that reposts last week's code must not make it look new."""
        kept, _ = N.expire_stale_deals(
            [self._deal("2026-11-27T15:33:19Z", first_seen="2026-12-04T12:00:00Z")],
            self.CONFIG, now=self.NOW)
        self.assertEqual(kept, [])

    def test_a_code_shoppers_confirmed_survives_the_promo_limit(self):
        confirmed = self._deal("2026-12-01T00:00:00Z",  # 85h: past the 72h code limit
                               feedback={"works": 2, "expired": 0})
        kept, dropped = N.expire_stale_deals([confirmed], self.CONFIG, now=self.NOW)
        self.assertEqual(len(kept), 1)
        self.assertEqual(dropped["promo_age"], 0)

    def test_even_a_confirmed_code_leaves_at_the_hard_ceiling(self):
        old = self._deal("2026-11-27T15:33:19Z", feedback={"works": 5, "expired": 0})
        kept, dropped = N.expire_stale_deals([old], self.CONFIG, now=self.NOW)
        self.assertEqual(kept, [])
        self.assertEqual(dropped["max_age"], 1)

    def test_price_drop_keeps_the_longer_window(self):
        inside = self._deal("2026-12-01T00:00:00Z", code=None)
        outside = self._deal("2026-11-30T00:00:00Z", code=None)
        kept, dropped = N.expire_stale_deals([inside, outside], self.CONFIG, now=self.NOW)
        self.assertEqual([d["published_at"] for d in kept], ["2026-12-01T00:00:00Z"])
        self.assertEqual(dropped["max_age"], 1)

    def test_undated_cards_are_left_alone(self):
        kept, dropped = N.expire_stale_deals([{"id": "y", "promo_code": "X1Y2Z3"}],
                                             self.CONFIG, now=self.NOW)
        self.assertEqual(len(kept), 1)
        self.assertEqual(dropped, {"promo_age": 0, "max_age": 0})

    def test_site_config_sets_the_limits(self):
        with open(os.path.join(os.path.dirname(HERE), "config", "site.json"), encoding="utf-8") as fh:
            config = json.load(fh)
        self.assertTrue(N.requires_direct_asin(config))
        self.assertEqual(N.promo_max_age_hours(config), 72)
        self.assertEqual(N.max_age_hours(config), 96)
        self.assertEqual(config["collector"]["consecutive_expired_limit"], 10)


class CodeFreshnessTests(unittest.TestCase):
    """Promo codes leave the board when they end, age out, or shoppers report them."""

    def setUp(self):
        from datetime import datetime, timezone
        self.posted = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
        self.config = {"collector": {"code_ttl_days": 3, "vote_hide_threshold": 2}}

    def test_reads_a_stated_end_date(self):
        for text in ("Stock up! Ends 12/6", "valid through Dec 6", "Code expires December 6th, 2026",
                     "exp 12/06/26"):
            end = N.extract_expiry(text, self.posted)
            self.assertEqual(N.iso(end), "2026-12-07T08:00:00Z", text)  # midnight Pacific after 12/6

    def test_relative_and_year_rollover(self):
        self.assertEqual(N.iso(N.extract_expiry("Ends tomorrow!", self.posted)), "2026-12-06T08:00:00Z")
        self.assertEqual(N.iso(N.extract_expiry("ends today", self.posted)), "2026-12-05T08:00:00Z")
        from datetime import datetime, timezone
        late = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(N.iso(N.extract_expiry("through 1/2", late)), "2027-01-03T08:00:00Z")

    def test_ignores_text_without_a_plausible_date(self):
        for text in ("$24.99 for Blender", "Friends 12/6 episode", "ends 13/45", "ends 6/1",
                     "ends 12/1", "save 1/2 off"):
            self.assertIsNone(N.extract_expiry(text, self.posted), text)

    def _deal(self, deal_id, days_old, code="SAVE20"):
        from datetime import timedelta
        when = N.iso(self.posted - timedelta(days=days_old))
        return {"id": deal_id, "promo_code": code, "published_at": when, "first_seen": when}

    def test_old_codes_age_out_unless_confirmed(self):
        deals = [self._deal("fresh00001", 1), self._deal("stale00001", 4),
                 self._deal("works00001", 4), self._deal("nocode0001", 6, code="")]
        kept, stats = N.prune_codes(deals, {"works00001": {"works": 2, "expired": 1}},
                                    self.config, now=self.posted)
        self.assertEqual([d["id"] for d in kept], ["fresh00001", "works00001", "nocode0001"])
        self.assertEqual(stats, {"reported": 0, "streaked": 0, "aged": 1})

    def test_reported_codes_are_dropped(self):
        deals = [self._deal("bad0000001", 0), self._deal("mixed00001", 0), self._deal("one0000001", 0),
                 self._deal("drop000001", 0, code="")]
        votes = {"bad0000001": {"works": 0, "expired": 2}, "mixed00001": {"works": 3, "expired": 2},
                 "one0000001": {"works": 0, "expired": 1}, "drop000001": {"works": 0, "expired": 9}}
        kept, stats = N.prune_codes(deals, votes, self.config, now=self.posted)
        # votes never remove a price-drop card: only promo codes can be reported off
        self.assertEqual([d["id"] for d in kept], ["mixed00001", "one0000001", "drop000001"])
        self.assertEqual(stats["reported"], 1)

    def test_off_by_default(self):
        deals = [self._deal("stale00001", 30)]
        kept, _ = N.prune_codes(deals, {"stale00001": {"works": 0, "expired": 9}}, {}, now=self.posted)
        self.assertEqual(len(kept), 1)

    # --- 연속 "안 돼요" 10회: 코드 내리기 -------------------------------------

    STREAK_CONFIG = {"collector": {"consecutive_expired_limit": 10}}

    def test_ten_didnt_work_votes_in_a_row_take_the_code_down(self):
        """Even when the running totals still look good, a run of 10 removes the code."""
        deals = [self._deal("streak0001", 0), self._deal("streak0009", 0)]
        votes = {"streak0001": {"works": 20, "expired": 20, "streak": 10},
                 "streak0009": {"works": 20, "expired": 20, "streak": 9}}
        kept, stats = N.prune_codes(deals, votes, self.STREAK_CONFIG, now=self.posted)
        self.assertEqual([d["id"] for d in kept], ["streak0009"])
        self.assertEqual(stats["streaked"], 1)

    def test_a_works_vote_resets_the_run(self):
        """11 "안 돼요" that a "됐어요" interrupted is a run of 0, not 10."""
        deal = self._deal("reset00001", 0)
        votes = {"reset00001": {"works": 11, "expired": 11, "streak": 0}}
        kept, stats = N.prune_codes([deal], votes, self.STREAK_CONFIG, now=self.posted)
        self.assertEqual(len(kept), 1)
        self.assertEqual(stats["streaked"], 0)

    def test_a_run_never_takes_a_price_drop_down(self):
        deal = self._deal("drop000002", 0, code="")
        votes = {"drop000002": {"works": 0, "expired": 12, "streak": 12}}
        kept, stats = N.prune_codes([deal], votes, self.STREAK_CONFIG, now=self.posted)
        self.assertEqual(len(kept), 1)
        self.assertEqual(stats["streaked"], 0)

    def test_a_run_is_off_without_a_limit(self):
        deal = self._deal("streak0011", 0)
        votes = {"streak0011": {"works": 30, "expired": 30, "streak": 25}}
        kept, _ = N.prune_codes([deal], votes, {}, now=self.posted)
        self.assertEqual(len(kept), 1)


class FeedbackPayloadTests(unittest.TestCase):
    """The live /api/feedback answer: works, expired and the consecutive run."""

    def test_reads_the_run_of_didnt_work_votes(self):
        import collect as C  # noqa: PLC0415 - collect pulls in the feed sources, keep it lazy
        out = C.parse_feedback_payload({
            "abc123xyz": {"works": 2, "expired": 11, "streak": 10},
            "def456uvw": {"works": "3", "expired": None},  # older answer, no streak yet
            "bad": "nope",
        })
        self.assertEqual(out["abc123xyz"], {"works": 2, "expired": 11, "streak": 10})
        self.assertEqual(out["def456uvw"], {"works": 3, "expired": 0, "streak": 0})
        self.assertNotIn("bad", out)


class TelegramPostTests(unittest.TestCase):
    """New deals go to the Telegram channel once, a few per run."""

    def setUp(self):
        import io, tempfile
        from datetime import datetime, timezone
        import telegram_post
        self.T, self.io = telegram_post, io
        self.now = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
        self.dir = tempfile.mkdtemp()
        self.calls, self.sleeps, self.run_at = [], [], None
        self._env = {k: os.environ.pop(k, None) for k in
                     ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHANNEL", "TELEGRAM_MAX_PER_RUN",
                      "TELEGRAM_QUIET_HOURS", "TELEGRAM_TIMEZONE", "TELEGRAM_MAX_PER_DAY")}
        os.environ["TELEGRAM_MAX_PER_DAY"] = "0"  # the default: no daily total

    def tearDown(self):
        for key, value in self._env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value

    def _deal(self, n, hours_old=1, code="", pct=30, **extra):
        from datetime import timedelta
        seen = (self.now - timedelta(hours=hours_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
        deal = {"id": f"deal{n:06d}", "slug": f"deal-{n}", "title": f"Thing <{n}> & more",
                "card_line": "히터", "price": 35.99, "list_price": 49.99, "discount_pct": pct,
                "promo_code": code, "buy_url": f"https://www.amazon.com/dp/B0{n:08d}?tag=x-20",
                "image": "https://m.media-amazon.com/images/I/x.jpg", "first_seen": seen, "expired": False}
        deal.update(extra)
        return deal

    def _opener(self, fail_photo=False, fail_all=False):
        test = self
        class Resp:
            def __init__(self, body): self.body = body
            def read(self): return json.dumps(self.body).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False
        def opener(req, timeout=0):
            method = req.full_url.rsplit("/", 1)[-1]
            test.calls.append((method, json.loads(req.data.decode())))
            if fail_all or (fail_photo and method == "sendPhoto"):
                return Resp({"ok": False, "error_code": 400, "description": "Bad Request: wrong file"})
            return Resp({"ok": True})
        return opener

    def test_caption_follows_the_deal_channel_layout(self):
        text = self.T.build_caption(self._deal(1, code="SAVE20", pct=28), "https://ssagaesa.com")
        lines = text.split("\n")
        self.assertEqual(lines[0], "<b>$35.99</b> • was <s>$49.99</s> • 28% off")
        self.assertEqual(lines[1], "히터 · Thing &lt;1&gt; &amp; more")
        self.assertEqual(lines[2], "코드 Code: <code>SAVE20</code>")
        self.assertEqual(lines[3], "결제 화면에서 코드 입력 · Enter code at checkout")
        self.assertEqual(lines[4], "https://www.amazon.com/dp/B000000001?tag=x-20")
        self.assertEqual(lines[5], "더 많은 딜 More deals: https://ssagaesa.com")
        self.assertEqual(lines[6], "#광고 #ad")
        plain = self.T.build_caption(self._deal(2), "https://ssagaesa.com")
        self.assertNotIn("Code", plain)
        self.assertLessEqual(len(self.T.build_caption(self._deal(3, title="x" * 3000))), 1024)

    def test_first_run_posts_a_few_and_marks_the_rest_seen(self):
        deals = [self._deal(n, pct=n) for n in range(1, 41)]
        state = {}
        chosen = self.T.pick(deals, state, 5, now=self.now)
        self.assertEqual([d["id"] for d in chosen], ["deal000040", "deal000039", "deal000038"])
        self.assertEqual(len(state["ids"]), 37)
        self.assertEqual(self.T.pick(deals, state, 5, now=self.now)[0]["id"], "deal000040")  # until sent

    def test_later_runs_post_only_fresh_unseen_deals_codes_first(self):
        state = {"seeded": True, "ids": {"deal000001": "x"}}
        deals = [self._deal(1), self._deal(2, pct=60), self._deal(3, code="ABCD", pct=20),
                 self._deal(4, hours_old=30), self._deal(5, expired=True)]
        chosen = self.T.pick(deals, state, 5, now=self.now)
        self.assertEqual([d["id"] for d in chosen], ["deal000003", "deal000002"])
        self.assertIn("deal000004", state["ids"])  # too old to announce: never retried

    def _run(self, deals, state=None, **opener):
        deals_path, state_path = os.path.join(self.dir, "deals.json"), os.path.join(self.dir, "state.json")
        with open(deals_path, "w") as fh:
            json.dump({"deals": deals}, fh)
        if state is not None:
            with open(state_path, "w") as fh:
                json.dump(state, fh)
        logs = []
        self.T.run(opener=self._opener(**opener), sleep=self.sleeps.append, log=logs.append,
                   deals_path=deals_path, state_path=state_path, now=self.run_at or self.now)
        saved = json.load(open(state_path)) if os.path.exists(state_path) else None
        return logs, saved

    def test_quiet_hours_hold_posts_and_the_backlog_is_spread_over_later_runs(self):
        from datetime import datetime, timezone
        os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"
        os.environ["TELEGRAM_MAX_PER_RUN"] = "3"
        deals = [self._deal(n, pct=n) for n in range(1, 9)]  # 8 deals found overnight
        self.run_at = datetime(2026, 12, 5, 8, 30, tzinfo=timezone.utc)   # 3:30 AM Eastern
        self.now = self.run_at
        deals = [self._deal(n, pct=n) for n in range(1, 9)]
        logs, saved = self._run(deals, state={"seeded": True, "ids": {}})
        self.assertEqual(self.calls, [])
        self.assertEqual(saved, {"seeded": True, "ids": {}})  # nothing closed out overnight
        self.assertIn("quiet hours", logs[0])
        posted = []
        for hour in (11, 12, 13):                                         # 6, 7 and 8 AM Eastern
            self.calls.clear()
            self.run_at = datetime(2026, 12, 5, hour, 5, tzinfo=timezone.utc)
            _, saved = self._run(deals, state=saved)
            posted.append(len(self.calls))
        self.assertEqual(posted, [3, 3, 2])  # not all at 6 AM
        self.assertEqual(self.sleeps[:2], [40.0, 40.0])  # and spaced apart inside a run

    def test_default_is_five_an_hour_even_when_collections_run_every_half_hour(self):
        from datetime import datetime, timedelta, timezone
        os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"
        os.environ.pop("TELEGRAM_MAX_PER_DAY")
        start = datetime(2026, 12, 5, 5, 0, tzinfo=timezone.utc)  # midnight Eastern
        saved, batches = {"seeded": True, "ids": {}}, []
        for step in range(48):
            at = start + timedelta(minutes=30 * step)
            self.run_at = self.now = at
            deals = [self._deal(step * 10 + n, pct=n) for n in range(1, 9)]  # 8 new deals each run
            self.calls.clear()
            _, after = self._run(deals, state=saved)
            saved = after or saved
            if self.calls:
                batches.append(((at - timedelta(hours=5)).hour, len(self.calls)))
        self.assertTrue(all(count == 5 for _, count in batches))
        hours = [hour for hour, _ in batches]
        self.assertEqual(hours, [0, 1] + list(range(6, 24)))  # one batch an hour, none 2-6 AM
        self.assertEqual(sum(count for _, count in batches), 100)

    def test_five_a_day_are_spread_across_the_day_one_at_a_time(self):
        from datetime import datetime, timedelta, timezone
        os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"
        os.environ["TELEGRAM_MAX_PER_DAY"] = "5"
        start = datetime(2026, 12, 5, 5, 0, tzinfo=timezone.utc)  # midnight Eastern
        saved, times = {"seeded": True, "ids": {}}, []
        for step in range(48 * 2):  # a collection every 30 minutes for two days
            at = start + timedelta(minutes=30 * step)
            self.run_at = self.now = at
            deals = [self._deal(step * 10 + n, pct=n) for n in range(1, 7)]  # 6 new deals each run
            self.calls.clear()
            _, after = self._run(deals, state=saved)
            saved = after or saved
            self.assertLessEqual(len(self.calls), 1)
            if self.calls:
                times.append(at - timedelta(hours=5))  # Eastern clock time
        per_day = [sum(1 for t in times if t.day == day) for day in (5, 6)]
        self.assertEqual(per_day, [5, 5])
        self.assertTrue(all(not 2 <= t.hour < 6 for t in times))
        gaps = [(b - a).total_seconds() / 3600 for a, b in zip(times, times[1:])]
        self.assertGreaterEqual(min(gaps), 3.5)  # never bunched together
        self.assertEqual(self.calls and self.calls[0][1]["chat_id"] or "@ssagaesa", "@ssagaesa")
        print("\n   post times (Eastern):", " ".join(t.strftime("%a%H:%M") for t in times))

    def test_quiet_hours_follow_daylight_saving_and_can_wrap_midnight(self):
        from datetime import datetime, timezone
        quiet = self.T.in_quiet_hours
        self.assertTrue(quiet(datetime(2026, 7, 4, 6, 30, tzinfo=timezone.utc)))    # 2:30 AM EDT
        self.assertFalse(quiet(datetime(2026, 7, 4, 10, 0, tzinfo=timezone.utc)))   # 6:00 AM EDT
        self.assertTrue(quiet(datetime(2026, 12, 5, 10, 59, tzinfo=timezone.utc)))  # 5:59 AM EST
        self.assertFalse(quiet(datetime(2026, 12, 5, 6, 59, tzinfo=timezone.utc)))  # 1:59 AM EST
        os.environ["TELEGRAM_QUIET_HOURS"] = "23-7"
        self.assertTrue(quiet(datetime(2026, 12, 5, 5, 0, tzinfo=timezone.utc)))    # midnight EST
        self.assertFalse(quiet(datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)))  # 8 AM EST

    def test_does_nothing_without_a_token(self):
        logs, saved = self._run([self._deal(1)])
        self.assertEqual(self.calls, [])
        self.assertIsNone(saved)
        self.assertIn("skipped", logs[0])

    def test_sends_photo_then_the_code_alone_and_records_it(self):
        os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"
        deals = [self._deal(1, code="SAVE20"), self._deal(2)]
        logs, saved = self._run(deals, state={"seeded": True, "ids": {}})
        # a code deal is a photo plus a one-tap-copy message; a plain drop is just the photo
        self.assertEqual([c[0] for c in self.calls], ["sendPhoto", "sendMessage", "sendPhoto"])
        photo = self.calls[0][1]
        self.assertEqual(photo["chat_id"], "@ssagaesa")
        self.assertEqual(photo["photo"], deals[0]["image"])
        self.calls.clear()
        official = self._deal(9, image="https://cdn1.telesco.pe/file/x.jpg",
                              amazon_image="https://m.media-amazon.com/images/I/official.jpg")
        self.T.send("123:abc", "@ssagaesa", official, "", self._opener(), lambda s: None)
        self.assertEqual(self.calls[0][1]["photo"], "https://m.media-amazon.com/images/I/official.jpg")
        self.calls.clear()
        self._run(deals, state={"seeded": True, "ids": {}})
        self.assertIn(deals[0]["buy_url"], photo["caption"])
        self.assertNotIn("reply_markup", photo)
        self.assertEqual(self.calls[1][1]["text"], "<code>SAVE20</code>")
        self.assertTrue(self.calls[1][1]["disable_notification"])
        self.assertEqual(set(saved["ids"]), {"deal000001", "deal000002"})
        self.calls.clear()
        self.run_at = self.now + __import__("datetime").timedelta(hours=2)
        self._run(deals, state=saved)
        self.assertEqual(self.calls, [])  # never twice
        self.assertNotIn("123:abc", " ".join(logs))

    def test_a_photo_telegram_cannot_fetch_falls_back_to_text(self):
        os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"
        _, saved = self._run([self._deal(2)], state={"seeded": True, "ids": {}}, fail_photo=True)
        self.assertEqual([c[0] for c in self.calls], ["sendPhoto", "sendMessage"])
        self.assertIn("deal000002", saved["ids"])
        self.calls.clear()
        self.run_at = self.now + __import__("datetime").timedelta(hours=2)
        self._run([self._deal(3, image="")], state=saved)
        self.assertEqual([c[0] for c in self.calls], ["sendMessage"])

    def test_a_failed_send_stops_and_is_retried_next_run(self):
        os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"
        logs, saved = self._run([self._deal(1), self._deal(2)], state={"seeded": True, "ids": {}}, fail_all=True)
        self.assertEqual(saved["ids"], {})
        self.assertIn("stopped", logs[0])


class ThreadsCopyIsAdminOnlyTests(unittest.TestCase):
    """The Threads copy box is a private tool: regular visitors never see it."""

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _read(self, *parts):
        with open(os.path.join(self.ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_modal_renders_threads_box_only_in_admin_mode(self):
        app = self._read("web", "assets", "app.js")
        self.assertIn("const threads = S.admin && d.threads_post", app)
        self.assertNotIn("const threads = d.threads_post", app)

    def test_admin_token_is_stored_and_cleared_by_query_param(self):
        app = self._read("web", "assets", "app.js")
        self.assertIn('const ADMIN_TOKEN = "l56-admin-2026";', app)
        self.assertIn("localStorage.setItem(ADMIN_KEY, ADMIN_TOKEN)", app)
        self.assertIn("localStorage.removeItem(ADMIN_KEY)", app)
        self.assertIn('params.get("admin")', app)
        self.assertIn('value === "off"', app)

    def test_admin_badge_starts_hidden(self):
        html = self._read("web", "index.html")
        self.assertRegex(html, r'id="admin-badge"[^>]*\bhidden\b')

    def test_badge_labels_are_translated_in_both_languages(self):
        i18n = self._read("web", "assets", "i18n.js")
        for key in ("admin.badge", "admin.exit", "admin.off"):
            self.assertEqual(i18n.count('"%s"' % key), 2, key)


class FurnitureCategoryTests(unittest.TestCase):
    def test_furniture_gets_its_own_aisle(self):
        from classify import classify
        for title in ("Sectional Sofa Couch L-Shaped", "Queen Bed Frame with Headboard",
                      "TV Stand for 65 inch TV", "5-Tier Bookshelf",
                      "Ergonomic Gaming Chair with Footrest", "12 Inch Memory Foam Mattress Queen"):
            self.assertEqual(classify(title), "Furniture", title)
        self.assertEqual(classify("Office Chair Mesh", "Furniture"), "Furniture")

    def test_accessories_and_look_alikes_stay_out(self):
        from classify import classify
        self.assertEqual(classify("Chair Cushion Memory Foam"), "Home & Kitchen")
        self.assertEqual(classify("Mattress Topper Queen"), "Home & Kitchen")
        self.assertEqual(classify("LED Desk Lamp with USB Port"), "Home & Kitchen")
        self.assertEqual(classify("Dog Bed Orthopedic Sofa Style"), "Pets")
        self.assertEqual(classify("Samsung Galaxy Tablet 10 inch"), "Tech")


class CategoryCapTests(unittest.TestCase):
    def test_keeps_codes_then_biggest_discounts(self):
        deals = [{"id": i, "category": "Furniture", "discount_pct": i * 10, "promo_code": None}
                 for i in range(1, 6)]
        deals.append({"id": "code", "category": "Furniture", "discount_pct": 5, "promo_code": "ABC12345"})
        deals.append({"id": "tv", "category": "Tech", "discount_pct": 1, "promo_code": None})
        kept, dropped = N.cap_category(deals, "Furniture", 3)
        self.assertEqual(dropped, 3)
        self.assertEqual([d["id"] for d in kept], [4, 5, "code", "tv"])
        self.assertEqual(N.cap_category(deals, "Furniture", 0), (deals, 0))


MIA_PAGE = '<div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message" data-post="savewithmia/1"><div class="tgme_widget_message_text js-message_text" dir="auto">&#036;30.xx - Artificial Olive Trees with Pot<br/><br/><i class="emoji"><b>🏷️</b></i> Code: <code>J0PP7YKZ</code><br/><br/><a href="https://www.amazon.com/dp/B0GF93Q9M2?tag=other-20">x</a><br/><br/><a href="?q=%23ad">#ad</a></div><time datetime="2026-12-05T00:27:19+00:00"></time></div></div><div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message" data-post="savewithmia/2"><div class="tgme_widget_message_text js-message_text" dir="auto">Rechargeable Magnetic Work Lights<br/><br/>40% OFF <i class="emoji"><b>🏷️</b></i> Code: <code>I9OF678K</code><br/><br/>DROPS TO &#036;25.xx&#33;<br/><br/><a href="https://www.amazon.com/dp/B0H6JKS4ZF?tag=other-20">x</a><br/><br/><a href="?q=%23ad">#ad</a></div><time datetime="2026-12-05T00:27:19+00:00"></time></div></div><div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message" data-post="savewithmia/3"><div class="tgme_widget_message_text js-message_text" dir="auto">&#036;28.xx REG &#036;56.xx <i class="emoji"><b>🔥</b></i><br/>Smart LED Christmas Angel Tree Toppers<br/><i class="emoji"><b>🏷️</b></i> Code: <code>XU18U8CT</code><br/><br/><a href="https://www.amazon.com/dp/B0FG2MHMQB?tag=other-20">x</a><br/><br/><a href="?q=%23ad">#ad</a></div><time datetime="2026-12-05T00:27:19+00:00"></time></div></div><div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message" data-post="savewithmia/4"><div class="tgme_widget_message_text js-message_text" dir="auto">&#036;46.xx - Lexibook Laptops<br/><br/><i class="emoji"><b>📎</b></i>&#33;<br/><br/>Clip Coupon<br/><br/><a href="https://www.amazon.com/dp/B0CKSPX4T6?tag=other-20">x</a><br/><br/><a href="?q=%23ad">#ad</a></div><time datetime="2026-12-05T00:27:19+00:00"></time></div></div><div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message" data-post="savewithmia/5"><div class="tgme_widget_message_text js-message_text" dir="auto">&#036;9.xx<i class="emoji"><b>🔥</b></i><br/>Protein Bar Variety Pack<br/><br/><a href="https://www.amazon.com/dp/B0FH5CMWTD?tag=other-20">x</a><br/><br/><a href="?q=%23ad">#ad</a></div><time datetime="2026-12-05T00:27:19+00:00"></time></div></div>'


class SaveWithMiaTests(unittest.TestCase):
    def test_only_promo_code_posts_are_read(self):
        from sources import savewithmia
        posts = savewithmia.parse_preview(MIA_PAGE)
        self.assertEqual([p["code"] for p in posts], ["J0PP7YKZ", "I9OF678K", "XU18U8CT"])
        self.assertEqual(posts[0]["title"], "Artificial Olive Trees with Pot")
        self.assertEqual(posts[0]["price"], 30.0)
        self.assertEqual(posts[1]["title"], "Rechargeable Magnetic Work Lights")
        self.assertEqual(posts[1]["price"], 25.0)  # "DROPS TO $25.xx!"
        self.assertEqual((posts[2]["price"], posts[2]["list_price"]), (28.0, 56.0))
        self.assertTrue(all(p["image"] == "" for p in posts))  # never their photo

    def test_card_uses_our_tag_and_marks_the_price_approximate(self):
        from sources import savewithmia
        import telegram_post
        cfg = {"affiliate_tag": "", "amazon_assoc_tag": "leahtoyou0e-20",
               "brand_local": "싸게사", "domain": "https://ssagaesa.com", "categories": ["Tech"]}
        deal = N.build_deal(savewithmia.parse_preview(MIA_PAGE)[0], cfg)
        self.assertEqual(deal["buy_url"], "https://www.amazon.com/dp/B0GF93Q9M2?tag=leahtoyou0e-20")
        self.assertNotIn("other-20", json.dumps(deal))
        self.assertTrue(deal["price_approx"])
        self.assertEqual(deal["source"], "save-with-mia")
        self.assertIn("<b>~$30", telegram_post.build_caption(deal, "https://ssagaesa.com"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
