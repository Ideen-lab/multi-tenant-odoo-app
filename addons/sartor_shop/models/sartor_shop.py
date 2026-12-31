import json
import logging
import urllib.request

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class SartorShop(models.Model):
    """Brand shop profile — one per tenant.

    Holds the brand identity the Sartor marketplace app renders (name, logo,
    cover, story, location, socials). Layered alongside product.template, not
    merged into it, so core product behaviour is untouched.
    """

    _name = "sartor.shop"
    _description = "Sartor Shop Profile"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char("Brand Name", required=True, tracking=True)
    tagline = fields.Char("Tagline")
    story = fields.Html("Brand Story")
    logo = fields.Binary("Logo", attachment=True)
    cover = fields.Binary("Cover Image", attachment=True)
    showcase_video_url = fields.Char(
        "Showcase Video URL",
        help="YouTube, Vimeo, or direct MP4 link shown on your brand page.",
    )

    location = fields.Char("Location")
    country_id = fields.Many2one("res.country", "Country")
    founded = fields.Char("Founded", help="e.g. 2019")

    website_url = fields.Char("Website")
    instagram = fields.Char("Instagram")
    twitter = fields.Char("Twitter / X")
    tiktok = fields.Char("TikTok")
    facebook = fields.Char("Facebook")
    pinterest = fields.Char("Pinterest")

    active = fields.Boolean(default=True)
    is_published = fields.Boolean("Visible on Sartor", default=False, tracking=True)

    # Link to the Sartor admin instance (Type-2 -> Type-1 join key).
    sartor_brand_id = fields.Char(
        "Sartor Brand ID", copy=False, readonly=True, tracking=True,
        help="Shared join key that links this shop to its record on the Sartor admin instance.",
    )
    last_sync_date = fields.Datetime("Last Synced", readonly=True, copy=False)

    product_count = fields.Integer(compute="_compute_product_count")
    product_template_ids = fields.One2many(
        "product.template", "sartor_shop_id", "Products", readonly=True,
    )

    _sql_constraints = [
        ("sartor_brand_id_uniq", "unique(sartor_brand_id)",
         "This shop is already linked to a Sartor brand record."),
    ]

    def _compute_product_count(self):
        for shop in self:
            shop.product_count = len(shop.product_template_ids)

    @api.model
    def get_or_create_singleton(self):
        """Return the tenant's single shop profile, creating it if missing."""
        shop = self.search([], limit=1)
        if not shop:
            company = self.env.company
            shop = self.create({"name": company.name or "My Brand"})
        return shop

    # ------------------------------------------------------------------
    # Publish sync: push this shop's listings to the Sartor admin instance.
    # ------------------------------------------------------------------
    def action_publish_to_sartor(self):
        self.ensure_one()

        # Admin instance: write directly to sartor.brand, skip HTTP.
        if self._is_admin_instance():
            return self._publish_locally()

        icp = self.env["ir.config_parameter"].sudo()
        admin_url = icp.get_param("sartor.admin_url")
        link_key = icp.get_param("sartor.link_key")
        if not admin_url or not link_key:
            raise UserError(
                "Sartor link is not configured. Set 'sartor.admin_url' and "
                "'sartor.link_key' in System Parameters."
            )

        payload = {
            "link_key": link_key,
            "brand": {
                "sartor_brand_id": self.sartor_brand_id,
                "name": self.name,
                "tagline": self.tagline,
                "story": self.story,
                "location": self.location,
                "country": self.country_id.name or "",
                "founded": self.founded,
                "website_url": self.website_url,
                "instagram": self.instagram,
                "twitter": self.twitter,
                "facebook": self.facebook,
                "pinterest": self.pinterest,
                "tiktok": self.tiktok,
                "showcase_video_url": self.showcase_video_url,
                "logo": self.logo.decode("utf-8") if self.logo else "",
                "cover": self.cover.decode("utf-8") if self.cover else "",
                "is_published": self.is_published,
            },
            "listings": self._collect_listings(),
        }
        req = urllib.request.Request(
            admin_url.rstrip("/") + "/lola365/api/sartor/admin/sync-listing",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # network/HTTP failure
            _logger.exception("Sartor publish failed")
            raise UserError("Could not reach the Sartor admin instance: %s" % exc)

        if result.get("sartor_brand_id") and not self.sartor_brand_id:
            self.sartor_brand_id = result["sartor_brand_id"]
        self.last_sync_date = fields.Datetime.now()
        self.message_post(body="Published %d listings to Sartor." % len(payload["listings"]))
        return True

    def _is_admin_instance(self):
        """True if sartor_admin_api is installed here (i.e. we ARE the admin)."""
        return bool(self.env["ir.module.module"].sudo().search_count([
            ("name", "=", "sartor_admin_api"),
            ("state", "=", "installed"),
        ]))

    def _publish_locally(self):
        """Admin-side publish: reuse sartor.brand.upsert_from_tenant, no HTTP."""
        brand_payload = {
            "sartor_brand_id": self.sartor_brand_id,
            "name": self.name,
            "tagline": self.tagline,
            "story": self.story,
            "location": self.location,
            "country": self.country_id.name or "",
            "founded": self.founded,
            "website_url": self.website_url,
            "instagram": self.instagram,
            "twitter": self.twitter,
            "facebook": self.facebook,
            "pinterest": self.pinterest,
            "tiktok": self.tiktok,
            "showcase_video_url": self.showcase_video_url,
            "logo": self.logo.decode("utf-8") if self.logo else "",
            "cover": self.cover.decode("utf-8") if self.cover else "",
            "is_published": self.is_published,
        }
        listings = self._collect_listings()
        brand_id = self.env["sartor.brand"].sudo().upsert_from_tenant(brand_payload, listings)
        if not self.sartor_brand_id:
            self.sartor_brand_id = brand_id
        self.last_sync_date = fields.Datetime.now()
        self.message_post(body="Published %d listings locally (admin)." % len(listings))
        return True

    def _collect_listings(self):
        listings = []
        for tmpl in self.product_template_ids:
            listings.append({
                "default_code": tmpl.default_code or str(tmpl.id),
                "name": tmpl.name,
                "list_price": tmpl.list_price,
                "description": tmpl.description_sale or "",
                "image_1920": tmpl.image_1920.decode("utf-8") if tmpl.image_1920 else "",
                "is_published": tmpl.sartor_published,
                "sizes": tmpl.sartor_sizes or "",
                "colors": tmpl.sartor_colors or "",
            })
        return listings
